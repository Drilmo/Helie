# Changelog

All notable changes to this project are written here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.4] - 2026-12-31

### Fixed

- Your messages, and the notices Helie hands to the coordinator, no longer wait for a command left running in the
  background. Claude Code lists a session as busy for as long as such a command runs, even though its turn is over: a
  coordinator that always keeps one, to wait for a CI run for example, received nothing more. They now go out as soon as
  its turn is over, and so do the messages to a child. The command keeps running and the session still learns that it
  has finished, though no longer with which exit code. A background agent or monitor is still waited for: handing over a
  message would cut it off.
- Just before it hands over a message, Helie checks once more that the session has not gone back to work, so as not to
  cut a turn that has just begun.

## [0.3.3] - 2026-12-26

### Fixed

- Pages no longer hang when the coordinator's conversation has grown very long (hundreds of megabytes, once it holds
  screenshots). When the conversation grew while pages were waiting to read it, each of them read it again from the start,
  one after the other; since 0.3.2 every page reads it, so the whole of Helie stopped answering. It now only reads what
  was added, line by line, without loading the file into memory.

## [0.3.2] - 2026-12-24

### Fixed

- What you have already answered leaves "to deal with" right away, on every open page. The count in the left column and in
  the top bar was only drawn when a page loaded, and followed the supervisor, which passes every minute: a child you had
  just answered stayed there until you opened another page. Pages now read it again every five seconds, as soon as you
  come back to them and when you send a message, and they take into account a message on its way, a permission you have
  given and a session back at work.
- A child the coordinator left to you leaves the list when you answer the coordinator, instead of waiting for the child to
  have worked again. When several are left to you, only the ones your message names leave; a message that speaks
  of no child counts when a single one was waiting as you sent it from Helie. It comes back if the coordinator finishes its
  turn without putting the child back to work.
- A command such as `/context`, a scheduled task or a message Helie writes itself no longer passes for your answer, and a
  command sent to the coordinator no longer hides the question it asked you.
- The home page title, the left column, the top bar and the notifications count the same things. An account to sign in
  again, a permission asked by a child the supervisor has not seen yet, and a pull request the coordinator leaves to you
  were missing from some of them.
- The notification about a permission asked by a brand new child opens that child, not the coordinator.
- A second question from the coordinator about the same child sends its own notification.
- A page that reloads itself no longer loses a form being sent, a text you typed or a panel you just opened, no longer asks
  again for a slow page that is on its way, and stays in place while Helie is stopped or restarting. The home page updates
  its title, its list and its projects in place.
- When the session list cannot be read, what was already dealt with no longer comes back, and a restart of Helie keeps the
  last good list.
- With Python 3.9, an error while delivering a message no longer stops the delivery of all the next ones.

## [0.3.1] - 2026-12-22

### Fixed

- A coordinator whose session stopped on an error (an API error, repeated crashes) now shows in what is waiting for you,
  in the count, in the notifications and on the project page. "Resume this session" and `coord/start-coordinator.sh` send
  it a message that puts it back to work: before, they only reopened the session, which then did nothing.
- A child that stopped or failed before finishing really gets back to work when you resume it from its page, and after an
  account switch or the end of a usage limit. The button that resumes all the stopped children does the same for them.
  Their sessions were only reopened: they showed as working, did nothing, and nothing warned you.
  `coord/resume-child.sh` now sends the message itself.
- A child you stopped yourself from the front stays stopped until you ask for it: an account switch, a change of
  permission mode and the coordinator leave it alone. A stopped child waiting for another pull request is only resumed
  once that one is merged.
- Changing the permission mode relaunches all the children concerned, not only the first one.
- A message is no longer sent to a session that Claude Code is bringing back after a crash, which made a second session,
  nor marked as failed because the list of sessions could not be read once.
- After an account switch, the children that could not be resumed are no longer counted as resumed, and the coordinator is
  told when there was not enough time to resume them all.
- Pausing a project while its children are being resumed stops there: the remaining ones are not put back to work.
- A failed child whose process is still open has the "Resume this session" button too.
- The thread of a session that stopped on an error says so when its process is still open, instead of "Available".

## [0.3.0] - 2026-12-22

### Added

- Linux, in beta: `helie init`, `helie refresh` and the front run on Linux, and on Windows through WSL. "Linux (beta)" in
  the README says what differs.
- Linux with systemd: the front and each project's supervisor start again after a crash and when you log in, as
  `systemd --user` units, and the supervisor asks the system not to sleep. Restarting or updating Helie does not stop
  your Claude sessions. `stop` removes the units.
- `helie front open` says when the front is stopped. Over SSH, it prints the command that opens the front from your own
  computer.
- `coord/start-coordinator.sh` says when the coordinator did not start, or when Claude Code does not seem to be signed in.
- A PDF left out of the search because `pdftotext` was missing is read once that tool is installed.

### Changed

- Pages and messages say "this computer" instead of "this Mac", except for what only macOS does.
- `helie init` in a folder named like a project whose folder is gone asks whether it is the same project, moved, or
  another one, instead of taking over its coordination.

### Security

- Linux, computer shared by several accounts: the front refuses connections from the other accounts. macOS is not
  protected yet.
- `~/.claude-coord` can be read by your account only.

### Fixed

- Two projects whose folders have the same name no longer share their plan, memory and supervisor: the second one is
  called `<name>-2`. On macOS, names that differ only in upper and lower case are the same name. Projects that already
  share a coordination folder: `helie refresh` names them, and `helie init` in the one that should get its own separates
  them; nothing is moved or deleted.
- A copy of an installed project no longer writes into the coordination of the original: `helie init` gives it its own.
  A project moved to another folder keeps its coordination, and its settings follow, also when your home folder was
  renamed.
- A coordinator that waits for your answer or your permission shows on the home page, in the count of things to deal
  with, and in the notifications.
- `helie refresh` no longer leaves `.new` files next to settings that only differ by what you added: test commands
  (`ALLOW_CMDS`), connectors, rules. It removes those of a previous version that have nothing left to bring.
  `ALLOW_CMDS` given again to an installed project is applied.
- `helie init` keeps `AUTO_CLEAN`, `AUTOSTART` and `FRONT` as they are in `coord/config.env`, and the last line of that file
  even when it has no line break.
- `coord/watch.sh stop` stops every supervisor loop of its project, also one that a second loop had hidden.
- The loop that publishes the front on Tailscale ends with its front: it can no longer publish a stopped front.
- The front says in one line that its port is taken.
- `helie refresh` forbids the front's port to your sessions however `FRONT_PORT` is written in `config.env` (without
  quotes, it was missed).
- A stale pid file no longer gets an unrelated program killed, or taken for the front or the supervisor.
- Two passes of the supervisor never run at the same time.
- Installed files are replaced in one step, even when `/tmp` is another file system: a session never reads a script
  that is missing or half written.
- An automatic switch left over from a previous launch is stopped whatever its parent process is.
- Stopping automatic switching can no longer hang when the stop arrives between two attempts.
- On Linux, a frozen child is reported on time, and the front starts without curl.

## [0.2.5] - 2026-12-20

### Changed

- In the Context tab, the actions of each section are buttons at its top, under its title: Ask for a change, Import
  and Consolidate for the memory (with its "advised" or "asked" mark), Add files, and Sort the artifacts. They were
  rows at the bottom of the lists, looking like the files.

## [0.2.4] - 2026-12-20

### Fixed

- The Context tab counts every artifact: its Artifacts section stopped at about 2,000 files and showed the most recent
  of those only, not of the whole folder. It now gives the real count and size, the 60 most recent files, and a link to
  all the others, folder by folder. The count at the bottom of the tab no longer stops after 0.6 seconds.

### Changed

- "Sort the artifacts" also proposes the data files of folders that hold at least 200 of them (states, measurements in
  bulk); the other files of these folders stay. The knowledge base leaves these files out as well.
- "Consolidate the memory" is advised from 20 memories of finished tasks, or when MEMORY.md is over its limit. It
  was advised past 40 memory files or an index three quarters full, and stayed so after a consolidation, whose theme
  files kept the count high.

## [0.2.3] - 2026-12-20

### Fixed

- While the vectors are being computed, the Search block gives the number of passages left from the start, instead of
  saying that the files are being read until the first batch is done.
- After the front starts an update, the Search block keeps the time of its last check instead of showing January 1st.

## [0.2.2] - 2026-12-20

### Added

- The Context tab has a Search block: whether keyword search and search by meaning work, the share of passages that
  have their vector, the size of the base, the last update and the last check. A banner at the top of the tab says
  when search does not fully work. Buttons open Ollama, install the model, update the base, rebuild it (the old one
  goes to the project trash) or check it again, and a "If search has a problem" panel gives the same steps for a
  terminal.
- The front keeps every project's knowledge base up to date in the background: an update every ten minutes (sooner
  while vectors are missing), and Ollama reopened when it stops answering. A switch in the Search block turns the
  reopening off.
- `coord/kb.sh health` prints the state of the base as JSON: a real keyword search, a real vector, the counts and the
  running update. `kb index` takes a lock (one update at a time) and writes its progress to `kb/state.json`.
- "Sort the artifacts" (Context tab): temporary folders, caches, logs and raw data over 64 KB, and exact copies, to
  tick and move to the project trash, without tokens. The folders of children still in progress and the files written
  in the last ten minutes are left alone.
- "Consolidate the memory" (Context tab): asks the coordinator to group the memories of finished tasks by theme,
  move the merged files to the project trash and bring MEMORY.md back under its limit. The tab advises it past 40
  memory files or when the index is nearly full. `coord/memory.sh archive` moves a memory file to the trash and takes
  it out of MEMORY.md.

### Changed

- The knowledge base indexes the artifacts more strictly: their folders follow `ignore.txt`, data files over 64 KB
  and profiles (heap snapshots, CPU profiles) are left out, and large text files are searched by keywords only. The
  base shrinks after a large cleanup.
- The coordinator reads `overview.brief.json`: the children still open and the ten most recent resolved ones. The full
  history stays in `overview.json`.

## [0.2.1] - 2026-12-18

### Changed

- With the automatic account switch on and at least two usable accounts, the coordinator no longer limits its
  launches by the usage: it launches up to the project's parallelism, and the switch moves to another account before
  the limit. The launch stop threshold and the 80% rule apply again when the switch is off. The front says so on the
  home page, in the weekly margin and in the events it hands to the coordinators.
- The README explains how the supervisor merges pull requests: who merges, the conditions, the repository
  without CI, refused merges and the cleanup that follows. Its diagram shows the pull requests merged into the
  main branch.

## [0.2.0] - 2026-12-14

### Added

- Helie is a package on PyPI: `uv tool install helie` (or `pipx install helie`), then `helie init` in a project's
  folder. No clone needed any more. Coming from 0.1.0 (a clone): `uv tool install helie`, then `helie refresh`
  installs the package's version in every project the front knows.
- The `helie` command: `init`, `version` (`--check` asks pypi.org for the latest version), `upgrade`, `refresh` and
  `front`. `helie upgrade` installs the new version with the tool that installed Helie (uv, pipx, Homebrew or pip),
  installs it again in every project the front knows, each with its own settings, and reloads the front.
- The front shows Helie's version at the bottom of its home page. Once a day it asks pypi.org for the latest one
  (`FRONT_UPDATE_CHECK='off'` turns this off), and offers an Update button when a newer version is out.

### Changed

- The installer no longer carries copies of the programs: it reads the files it installs from the Helie folder (the
  package, or a clone). It went from 29,000 lines to about 1,100, and each program or template is edited once, in its
  own file. The files written into each project (the `coord/` scripts, the agents and the workflow) are now in
  `templates/`.

### Fixed

- After an update, the installer reloads only the front of its own installation: a front of another home folder
  answering on the same port is left alone.
- The front no longer passes its data folder to the programs it runs under the name `FRONT`, the installer's on/off
  setting.
- Running the installer again keeps the project's permission mode, including the one without safeguards chosen from
  the front, instead of proposing `auto` in a `coord/config.env.new`.

### Security

- Sessions may not run `helie` (a deny rule, added to existing projects at the next installation): upgrading Helie
  and driving the front stay yours.

## [0.1.0] - 2026-12-13

First public release.

- One coordinator per project, in a single repository or across several.
- Children that work in the background, each in its own worktree, and open their own pull request.
- A supervisor that uses no tokens: it resumes sessions after a usage limit, tells you when someone waits for you,
  can merge a pull request whose CI is green, and cleans up after finished tasks.
- A local web front: what waits for you, your projects, the thread of each session, answers and permissions,
  settings, statistics, Claude account usage, notifications, scheduled tasks and dictation.
- A project memory and a local knowledge base, with keyword search (SQLite FTS5) and search by meaning (Ollama).
- English and French, in the front, the installer and the scripts.

Helie was developed privately under the name Orbite before this release. The `ORBITE_*` environment variables and
the old plan-server name are still accepted.

[0.3.4]: https://github.com/Drilmo/Helie/releases/tag/v0.3.4
[0.3.3]: https://github.com/Drilmo/Helie/releases/tag/v0.3.3
[0.3.2]: https://github.com/Drilmo/Helie/releases/tag/v0.3.2
[0.3.1]: https://github.com/Drilmo/Helie/releases/tag/v0.3.1
[0.3.0]: https://github.com/Drilmo/Helie/releases/tag/v0.3.0
[0.2.5]: https://github.com/Drilmo/Helie/releases/tag/v0.2.5
[0.2.4]: https://github.com/Drilmo/Helie/releases/tag/v0.2.4
[0.2.3]: https://github.com/Drilmo/Helie/releases/tag/v0.2.3
[0.2.2]: https://github.com/Drilmo/Helie/releases/tag/v0.2.2
[0.2.1]: https://github.com/Drilmo/Helie/releases/tag/v0.2.1
[0.2.0]: https://github.com/Drilmo/Helie/releases/tag/v0.2.0
[0.1.0]: https://github.com/Drilmo/Helie/releases/tag/v0.1.0
