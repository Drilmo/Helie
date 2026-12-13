export const meta = {
  name: 'ship-task',
  description: 'Carries a task (a TASK.md file) from start to finish: exploration, plan, edits, tests, review',
  phases: [
    { title: 'Exploration' },
    { title: 'Plan' },
    { title: 'Edits' },
    { title: 'Checks' },
    { title: 'Review' },
  ],
}

// Input: the path of the TASK.md (a string), or an object { task, kb, graph, planOnly, plan }.
//   kb: "command"   -> command to search the project knowledge
//   graph: "file"   -> graph of the repository code (graphify)
//   planOnly: true  -> stops after the plan and returns it (validation by the coordinator)
//   plan: [...]     -> skips the exploration and the plan, applies this already validated plan
const input = typeof args === 'string' ? { task: args } : (args || {})
const task = input.task
if (!task) throw new Error('ship-task: give the path of the TASK.md file as input')

const kbNote =
  (input.kb
    ? `\n\nProject knowledge: if the task refers to a document, a specification or a decision, look it up with the command ${input.kb} search "your question", then open only the useful passages. Never read the whole knowledge folder.`
    : '') +
  (input.graph
    ? `\n\nCode map: before exploring by hand, query the repository graph with graphify query "identifiers" --graph ${input.graph} (or graphify path "A" "B" --graph ${input.graph}, graphify explain "X" --graph ${input.graph}). Use the real names from the code. The graph reflects the main branch.`
    : '')

const PLAN = {
  type: 'object',
  required: ['steps'],
  properties: {
    steps: {
      type: 'array',
      items: {
        type: 'object',
        required: ['title', 'instructions'],
        properties: {
          title: { type: 'string' },
          instructions: { type: 'string' },
          files: { type: 'array', items: { type: 'string' } },
          test: { type: 'string' },
        },
      },
    },
    risks: { type: 'string' },
  },
}
const EDIT = {
  type: 'object',
  required: ['done', 'summary'],
  properties: {
    done: { type: 'boolean' },
    summary: { type: 'string' },
    mechanical: {
      type: 'array',
      items: {
        type: 'object',
        required: ['file', 'old', 'new'],
        properties: { file: { type: 'string' }, old: { type: 'string' }, new: { type: 'string' } },
      },
    },
  },
}
const CHECK = {
  type: 'object',
  required: ['passed', 'summary'],
  properties: { passed: { type: 'boolean' }, summary: { type: 'string' } },
}
const REVIEW = {
  type: 'object',
  required: ['ok', 'blocking'],
  properties: {
    ok: { type: 'boolean' },
    blocking: { type: 'array', items: { type: 'string' } },
    minor: { type: 'array', items: { type: 'string' } },
  },
}

let steps = Array.isArray(input.plan) ? input.plan : null
let risks = ''

if (!steps) {
  const map = await agent(
    `Read the task described in ${task}. Find in this repository the files and symbols concerned. Return paths, symbols and a short summary. Modify nothing.${kbNote}`,
    { label: 'explore', phase: 'Exploration', agentType: 'scout', model: 'haiku', effort: '@@EFFORT_SCOUT@@' }
  )
  const plan = await agent(
    `Read the task described in ${task}.\n\nExploration notes:\n${map || '(none)'}\n\nWrite a plan with as few steps as possible. Each step is run by a separate agent, which costs: one step = one coherent set of file edits, and a simple task fits in a single step. No step that modifies nothing (checking the starting state, running the tests again, checking the scope): the tests and the review have their own phases after the edits. No commit, push or PR step: the child session takes care of it after the workflow. For each step: a title, precise instructions, the files touched and the test command that validates it. Paths relative to the repository root, never absolute paths. Also state the risks. Modify nothing.${kbNote}`,
    { label: 'plan', phase: 'Plan', agentType: 'planner-reviewer', model: 'opus', effort: '@@EFFORT_PLANNER@@', schema: PLAN }
  )
  if (!plan || !plan.steps || !plan.steps.length) throw new Error('ship-task: no plan produced')
  steps = plan.steps
  risks = plan.risks || ''
}

if (input.planOnly) return { task, plan: steps, risks }

const planTitles = steps.map(s => s.title)
const planTests = Array.from(new Set(steps.map(s => s.test).filter(Boolean)))
const testsNote = planTests.length
  ? `Test commands planned by the plan: ${planTests.join(' ; ')}. Run them as they are, one per call, from the current folder.`
  : `Look for the commands in CLAUDE.md, package.json, Makefile or the equivalent, with Read and ls.`
const reports = []
let check = null
let review = null
const MAX_ROUNDS = 3 // one pass, then 2 correction rounds at most
let interrupted = false // an agent was stopped (usage limit, manual stop): no "correction" is launched into the void

for (let round = 1; round <= MAX_ROUNDS; round++) {
  for (let i = 0; i < steps.length; i++) {
    const s = steps[i]
    const r = await agent(
      `Task: ${task}\n\nApply only this step, in the current working folder.\nStep: ${s.title}\nInstructions: ${s.instructions}\nFiles: ${(s.files || []).join(', ') || 'to be determined'}\nTest: ${s.test || 'the relevant tests'}\n\nStay within the scope. Do not commit and do not push. Purely mechanical and fully specified changes (renaming, import, formatting): do not make them, list them in "mechanical" with the file, the exact old text and the new text.`,
      { label: `edit ${round}.${i + 1}`, phase: 'Edits', agentType: 'editor', model: 'sonnet', effort: '@@EFFORT_EDITOR@@', schema: EDIT }
    )
    reports.push({ round, step: s.title, done: !!(r && r.done), summary: r ? r.summary : 'agent interrupted' })
    if (!r) {
      interrupted = true
      break
    }
    const mech = r.mechanical || []
    for (let j = 0; j < mech.length; j++) {
      const m = mech[j]
      await agent(
        `Ultra-precise edit. In the file ${m.file}, replace exactly this text:\n${m.old}\nwith:\n${m.new}\nChange nothing else, then confirm.`,
        { label: `exact ${round}.${i + 1}.${j + 1}`, phase: 'Edits', agentType: 'scout', model: 'haiku', effort: '@@EFFORT_SCOUT@@' }
      )
    }
  }
  if (interrupted) break

  check = await agent(
    `Run the tests and the lint of this repository. ${testsNote} Put a time limit on each command: if one does not finish, stop it and say which one, without waiting any longer. Modify no file. Set passed to true only if everything you ran passes, and otherwise summarize what fails.`,
    { label: `tests ${round}`, phase: 'Checks', agentType: 'editor', model: 'sonnet', effort: 'medium', schema: CHECK }
  )
  review = await agent(
    `Review the changes of the current branch against the main branch (git status, git diff) with regard to the task ${task}.\nTest result: ${check ? check.summary : 'unknown'}\n\nSet ok to true if there is no blocking problem. List the blocking problems with file and line, then the minor remarks. Modify nothing.`,
    { label: `review ${round}`, phase: 'Review', agentType: 'planner-reviewer', model: 'opus', effort: '@@EFFORT_PLANNER@@', schema: REVIEW }
  )

  if (!check || !review) {
    interrupted = true
    break
  }
  const testsOk = !!check.passed
  const reviewOk = !!review.ok
  if (testsOk && reviewOk) break
  if (round === MAX_ROUNDS) {
    log('Blocking problems remain after 2 correction rounds: stopping.')
    break
  }
  const blocking = review.blocking ? review.blocking.slice() : []
  if (!testsOk) blocking.unshift('The tests or the lint fail: ' + check.summary)
  if (!blocking.length) break
  steps = blocking.map((b, k) => ({ title: 'Fix ' + (k + 1), instructions: b }))
}

if (interrupted) {
  log('An agent was interrupted (usage limit or manual stop): stopping without a correction round. Relaunch the workflow to resume.')
}

return {
  task,
  ok: !interrupted && !!(check && check.passed && review && review.ok),
  interrupted,
  plan: planTitles,
  risks,
  edits: reports,
  check,
  review,
}
