<div align="center">

<img src="https://raw.githubusercontent.com/Drilmo/Helie/main/docs/logo.png" width="96" height="96" alt="Helie logo">

# Helie

**Parallel Claude Code sessions, one pull request each, one page to follow them all.**

[![tests](https://github.com/Drilmo/Helie/actions/workflows/tests.yml/badge.svg)](https://github.com/Drilmo/Helie/actions/workflows/tests.yml)
[![release](https://img.shields.io/github/v/release/Drilmo/Helie)](https://github.com/Drilmo/Helie/releases)
[![license: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](https://github.com/Drilmo/Helie/blob/main/LICENSE)
![macOS and Linux (beta)](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20(beta)-lightgrey)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)

[Quick start](#quick-start) · [How it works](#how-it-works) · [FAQ](#faq) · [Contributing](https://github.com/Drilmo/Helie/blob/main/CONTRIBUTING.md) · [Français](https://github.com/Drilmo/Helie/blob/main/README.fr.md)

<img src="https://raw.githubusercontent.com/Drilmo/Helie/main/docs/demo-en.gif" width="100%" alt="Helie on the desktop: the opening, the home page, a project, a child's thread and the statistics">

</div>

## Why

Claude Code is great at one task in one terminal. Run several at once and you juggle terminals, branches and
permission prompts, and you no longer know which session is waiting for you.

Helie gives each project a **coordinator** session that splits the work and launches **child** sessions in the
background. Each child works in its own worktree, on its own branch, and opens its own pull request. A
**supervisor** that uses no tokens keeps them going and, if you allow it, merges their pull requests. A **local web
page** shows everything and lets you answer the sessions from your computer, or from your phone over Tailscale.

## Quick start

From the root of your project (a git repository, or a folder whose subfolders are repositories):

```sh
uv tool install helie      # or: pipx install helie
helie init
```

Before the first task:

1. single-repository project: commit `.claude/agents` and `.claude/workflows`, since children work in worktrees,
   which only see what is committed;
2. open `claude` once in each repository and accept the trust prompt, otherwise the children do not start.

Then start the coordinator and open the front:

```sh
coord/start-coordinator.sh        # the coordinator, and the supervisor with it
helie front open                  # the front; from your phone, over Tailscale: coord/front.sh url
```

You need macOS or Linux (in [beta](#linux-beta)), a recent [Claude Code](https://docs.claude.com/en/docs/claude-code) signed in to your account,
git, the [GitHub CLI](https://cli.github.com/) and Python 3.9 or newer (the one that ships with macOS is enough).
See [Requirements](#requirements).

### A first task

Open the coordinator's thread in the front and say what you want, in plain words:

> Add pay in three installments to checkout, for carts between €150 and €2,000. Also fix the shipping fee
> calculation for orders under 1 kg.

The coordinator writes one task per need and launches two children. Each one explores the code, plans, edits,
tests, has its work reviewed, then opens a pull request. When a child needs a permission or an answer, the front
shows its request at the top of the home page and, once you have turned notifications on, notifies your phone. You
open the child's page, answer, and the child goes on. You merge the pull requests yourself, or let the supervisor
merge them: see [Merging pull requests](#merging-pull-requests).

## Features

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Drilmo/Helie/main/docs/screenshots/en/phone-dark.png">
  <img src="https://raw.githubusercontent.com/Drilmo/Helie/main/docs/screenshots/en/phone-light.png" alt="Helie on a phone: the home page, a project and a child's thread">
</picture>

- **One coordinator per project.** It keeps the plan, splits the work, launches the children, talks to them and
  reviews their results. A project can live in a single repository or bring several repositories together.
- **Children in the background.** Each one carries a task from start to finish in its own worktree, and opens a PR.
- **A supervisor with no tokens.** It resumes sessions after a usage limit, tells you when someone is waiting for
  you, merges the finished PRs if you allow it, and cleans up after finished tasks.
- **The front.** What is waiting for you, your projects, the thread of each session. Answer and grant permissions,
  set the model, the effort and the parallelism. Notifications on your phone, scheduled tasks, and dictation
  transcribed on the Mac (macOS only).
- **Statistics.** Tokens, CI, merge delays, lines of code, languages, contributors, and the usage of your Claude
  accounts, with an automatic switch when one gets close to its limit.
- **A project memory and a local knowledge base.** Shared by the coordinator and the children. Search combines
  keywords (SQLite FTS5) and meaning (vectors computed locally by Ollama).
- **In English or in French.** The front, the installer and the scripts speak both, and the sessions write to you
  in your language.

<details>
<summary>Project statistics</summary>

<img src="https://raw.githubusercontent.com/Drilmo/Helie/main/docs/screenshots/en/desktop-stats.png" alt="A project's statistics: pace, merge delays, quality, repositories">
</details>

*The screenshots show invented projects and data.*

## How it works

```mermaid
flowchart TB
    you(["You, on the computer or the phone"]) <--> front["Front<br>local web page"]
    front <--> coord["Coordinator<br>Claude Code session"]
    coord -->|launches| kids
    subgraph kids ["Children, each in its own worktree and branch"]
        direction LR
        c1["Child 1"] -->|opens| pr1["Pull request"]
        c2["Child 2"] -->|opens| pr2["Pull request"]
    end
    kids -->|"merged by you, or by the supervisor"| main["Main branch"]
    sup["Supervisor<br>no tokens"] -.->|notifies| coord
    sup -.->|resumes, merges, cleans up| kids
```

Everything runs on your computer. The sessions are ordinary Claude Code sessions (`claude --bg`), started with the
agents and the workflow that the installer writes. The coordination (plan, tasks, memory, knowledge, log) lives in
`~/.claude-coord/<project>/`. The front is a small Python server with no dependency, which listens on `127.0.0.1`
and is published only on your Tailscale network.

### Merging pull requests

The coordinator and the children never merge: `gh pr merge` is denied to them. A pull request is merged by you, or
by the supervisor if you turn on `AUTO_MERGE` (off by default), at installation or with "Merge PRs without me" in
the project page's Settings on the front.

The supervisor merges a child's pull request when:

- the child has finished: it is no longer working, it is not paused, and it is waiting neither for you nor for
  another pull request;
- the CI of the pull request is green. In a repository without CI on its pull requests, nothing checks the work
  again: the pull request is merged as soon as the child has finished, and at least three minutes after it was
  opened;
- no review asks for changes, and the pull request has no conflict with the main branch;
- its branch is the branch of the child's worktree.

A draft pull request is first marked ready. The merge uses `MERGE_METHOD` (`squash` by default): if the repository
refuses that method, the supervisor merges no other way. A refused merge is shown on the front and passed to the
coordinator, which sends the child what to fix, for example to merge the main branch into its own after a
conflict. The supervisor tries again ten minutes later, five times at most. Once the pull request is merged, it
deletes the child's session and working folder (`AUTO_CLEAN`, on by default); Claude Code refuses by itself if
uncommitted or unpushed work remains.

## Requirements

- **macOS**, where Helie is designed and tested, or **Linux**, in beta: see [Linux](#linux-beta).
- **[Claude Code](https://docs.claude.com/en/docs/claude-code)**, recent (background sessions with `claude --bg`),
  signed in to your account.
- **git**, and **Python 3.9 or newer**: the one that ships with macOS is enough.
- **[uv](https://docs.astral.sh/uv/)** or **[pipx](https://pipx.pypa.io/)**, to install the `helie` command
  (`brew install uv`).
- **[GitHub CLI](https://cli.github.com/)** (`gh`), signed in: to follow PRs and their CI, and to merge them.

Optional:

| Tool | For |
|---|---|
| [Tailscale](https://tailscale.com/) | opening the front from your other devices, on your private network |
| [Ollama](https://ollama.com/) with `bge-m3` | search by meaning in the knowledge base |
| [claude-swap](https://pypi.org/project/claude-swap/) (`uv tool install claude-swap`) | several Claude accounts, and switching between them |
| [MacParakeet](https://github.com/moona3k/macparakeet) (`macparakeet-cli`) and `ffmpeg` | dictation, transcribed on the Mac |

### Linux (beta)

Linux support is new: expect rough edges, and please report them.

- Install git, Python 3.9 or newer and curl with your distribution's package manager.
- Install Claude Code with its [official installer](https://docs.claude.com/en/docs/claude-code/setup), then open
  `claude` once and sign in.
- Install `gh` from <https://cli.github.com>, not from Ubuntu or Debian: their packages are too old or
  broken.
- Install Helie with `uv tool install helie` or `pipx install helie`, never with `pip` on a recent Ubuntu or Debian,
  which refuses it. If `helie` or `claude` is then not found, run `pipx ensurepath` (with pipx) or
  `uv tool update-shell` (with uv), then open a new terminal.
- On a machine shared by several accounts, each account needs its own front port: run `helie front stop`, set
  `FRONT_PORT` in `~/.claude-coord/_front/config.env`, then run `helie refresh` (it forbids that port to your
  sessions) and `helie front start`.
- Not available on Linux: dictation and iMessage notifications.
- Automatic restart uses `systemd --user` (systemd 240 or later): the front and each project's supervisor come back
  after a crash and when you log in again. Without it (container, WSL without systemd, OpenRC), they start as plain
  processes: run `coord/start-coordinator.sh` again after a restart of the computer.
- The services keep the `PATH`, proxy, certificate and language variables of the terminal that last ran `start`
  (`coord/watch.sh start`, `coord/front.sh start`), and the desktop's SSH agent. Run it again after changing them, then
  `coord/front.sh restart`. Sessions launched by the front have no SSH agent of an SSH login: prefer HTTPS remotes
  (`gh auth setup-git`).
- When you log out, systemd stops everything your account runs. On a server you reach over SSH, keep it running with
  `loginctl enable-linger "$USER"` (with `sudo` if refused); Helie tells you but never turns it on for you.
- Sleep: the supervisor asks `systemd-inhibit` to block idle and sleep. A machine without a desktop, or without
  polkit, may refuse one or both: check with `systemd-inhibit --list`.
- On a machine you reach over SSH, the front listens on that machine only: open a tunnel from your computer with
  `ssh -L 8765:127.0.0.1:8765 user@machine`, then open <http://127.0.0.1:8765> (`helie front open` prints the
  command).
- To publish the front on Tailscale, allow your account once: `sudo tailscale set --operator=$USER`.
- Under WSL, keep a WSL window open: Microsoft says that services do not keep WSL alive.

## Installation

Helie is a Python package with no dependency. Install it once with uv or pipx, then set it up in each project from
its folder:

```sh
uv tool install helie                     # or: pipx install helie

cd ~/Code/my-project                      # the root of a git repository…
helie init                                # agents and workflow in the repository's .claude/ (to commit)

cd ~/Code/my-product                      # …or a folder whose subfolders are repositories
helie init                                # multi-repository project: agents in ~/.claude
```

`helie init --user` keeps the agents and the workflow in your personal Claude folder. Running `helie init` again
updates the project: the programs are replaced, the files you fill in yourself are never touched, and when your
settings, agents or workflow differ from the new version, it is written next to them (`.new`) so that you can
compare. Once the front runs, you can also add projects from it.

At the end, it lists the next steps. The main ones:

1. commit `.claude/agents` and `.claude/workflows` (single-repository project), since children only see what is
   committed;
2. fill in `~/.claude-coord/<project>/project/INSTRUCTIONS.md`, the project's standing rules;
3. read `coord/child-settings.json`, the list of what children may do without asking you;
4. open `claude` once in each repository and accept the trust prompt;
5. start the coordinator: `coord/start-coordinator.sh`.

Then open the front: <http://127.0.0.1:8765> on that computer, or the address given by `coord/front.sh url`.

### Version and updates

| Command | Effect |
|---|---|
| `helie version` | the installed version; with `--check`, also the latest one on pypi.org |
| `helie upgrade` | installs the latest version with the tool that installed Helie (uv, pipx, Homebrew or pip), then installs it again in every project the front knows, and reloads the front |
| `helie refresh` | installs the current version again in every project the front knows |
| `helie front start\|stop\|status\|open` | drives the front |

The front shows the version at the bottom of its home page. Once a day it asks pypi.org for the latest version
(nothing else is sent or read), and when a newer one is out, it offers an **Update** button that runs
`helie upgrade`. To turn the check off, add `FRONT_UPDATE_CHECK='off'` to `~/.claude-coord/_front/config.env`, then
run `helie front restart`. An upgrade waits for the messages on their way to a session, each project keeps its own
settings, and when you had changed a file that the new version changes too, the new version is written next to it
(`.new`), as with `helie init`.

To work on Helie itself, clone it and run its installer from your project's folder:
`bash ~/Helie/install-coordinator.sh`. That copy is updated with `git pull`, then by running its installer again; the
front offers no update for it.

### Main settings

They are passed as environment variables at installation. Most of them can then be changed from the front, in the
project page's Settings. The full list is at the top of `install-coordinator.sh`.

| Variable | Default | Effect |
|---|---|---|
| `PROFILE` | `eco` | `eco`, `max` (ultracode, xhigh effort, very token-hungry) or `test` (the cheapest) |
| `PERMISSION_MODE` | `auto` | `auto`, or `acceptEdits` so that any command outside the list is asked of you |
| `ALLOW_CMDS` | | test and lint commands allowed without asking, for example `"npm test,npm run lint"` |
| `MAX_CHILDREN` | `2` (`3` with `max`, `1` with `test`) | number of children working in parallel |
| `COORD_MODEL`, `CHILD_MODEL` | `opus` | model of the coordinator and of the children |
| `AUTO_MERGE` | `off` | `on`: the supervisor merges a finished PR whose CI is green, or that has no CI ([details](#merging-pull-requests)) |
| `MERGE_METHOD` | `squash` | `squash`, `merge` or `rebase` |
| `FRONT` | `on` | the front shared by all your projects |
| `AUTOSTART` | `on` | macOS, and Linux with systemd: the supervisor and the front start again on their own when you log in |
| `HELIE_LANG` | the language already chosen, else the system's | `en` or `fr`; the front's "Language" setting takes over afterwards |

### What the installation writes on your machine

| Where | What |
|---|---|
| `<project>/coord/` | the project's commands (`start-coordinator.sh`, `front.sh`, `watch.sh`…) |
| `<project>/.claude/` or `~/.claude/` | the sessions' agents and workflow |
| `~/.claude-coord/<project>/` | the coordination: plan, children, memory, knowledge, log. One per project: a second folder with the same name becomes `<project>-2` |
| `~/.claude-coord/_bin/` | the shared programs: front, search, statistics…, and a copy of the installer with its files, which the front runs to add a project |
| `~/.claude-coord/_front/` | the front's data (or the `HELIE_DATA` folder) |
| `~/Library/LaunchAgents/com.claude-coord.*.plist` | macOS: automatic start of the front and of the supervisor, written when they first start |
| `~/.config/systemd/user/helie-front.service`, `helie-watch-<project>.service` | Linux: the same, as systemd user units; each has a folder `….service.d/` with the variables kept from your terminal (readable by you only), and a link in `default.target.wants/` |

The front adds only its own publication to Tailscale (`tailscale serve`, port 8443), and removes it when it stops.
`coord/front.sh stop` stops the front, and `coord/watch.sh stop` the project's supervisor (each project has its own);
on macOS and Linux, both remove their start-up registration.

### Uninstall

1. In each project, stop the supervisor (`coord/watch.sh stop`), then once stop the front (`coord/front.sh stop`):
   this removes the start-up registrations and the Tailscale publication.
2. Remove the command: `uv tool uninstall helie` (or `pipx uninstall helie`).
3. Delete what you no longer want: `<project>/coord/`, the agents and workflow in `.claude/`, and `~/.claude-coord/`
   (it holds your plans, memory and knowledge).

To remove a single project, delete it from its page in the front: that also stops its supervisor, which otherwise keeps
looking for the project's folder.

## Security

The front listens on `127.0.0.1` and is published only on your Tailscale network, never on the Internet. Only you,
the owner, can act: the other members of the network can only read. On Linux, the computer's other user accounts are
refused; on macOS they are not yet, so do not run the front on a Mac shared by several open sessions. Every form
carries a token specific to the installation. Details, and how to report a vulnerability: [SECURITY.md](https://github.com/Drilmo/Helie/blob/main/SECURITY.md).

Claude Code sessions edit code and run commands. Read `coord/child-settings.json`, the list of what children may
do without asking you, before you start a project.

## FAQ

**Does it work on Linux or Windows?**
Linux is supported in beta: see [Linux](#linux-beta) for what differs. Windows is not supported; under WSL, Helie
runs as on Linux, as long as a WSL window stays open.

**Does it use more tokens than Claude Code alone?**
The supervisor and the front call no model. The coordinator and each child are ordinary Claude Code sessions and use
tokens as any session does, the coordinator included when it is woken up to handle an event. `PROFILE` and
`MAX_CHILDREN` set how much runs at once, and the front shows what each project consumes.

**Where does my code go?**
Helie has no server. Your code goes where Claude Code, your git and your `gh` send it: to Anthropic, as with any
Claude Code session, and to your GitHub. The children push their branches and open pull requests, the supervisor
reads the pull requests and their CI and merges them if `AUTO_MERGE=on`, and the front publishes or clones a
repository when you ask it to. The front, the memory and the knowledge base stay on your computer. Notifications go
through your browser's push service as an encrypted block, or, on macOS, through iMessage if you turn it on; they carry a
title and a short line, such as the command waiting for your permission.

**Can I use several Claude accounts?**
Yes, with [claude-swap](https://pypi.org/project/claude-swap/), a separate tool. The front shows the usage of each account and can
switch automatically when one gets close to its limit.

**Why "Helie"?**
From the Greek *hēlios*, the sun: the coordinator sits at the center and the children orbit around it, as in the
icon.

## Contributing

Bug reports, ideas and pull requests are welcome. [CONTRIBUTING.md](https://github.com/Drilmo/Helie/blob/main/CONTRIBUTING.md) explains how the code is
organized and what to check before a pull request. Issues labelled
[good first issue](https://github.com/Drilmo/Helie/labels/good%20first%20issue) are a good place to start.

### Contributors

<a href="https://github.com/Drilmo/Helie/graphs/contributors">
  <img alt="Helie's contributors" src="https://contrib.rocks/image?repo=Drilmo/Helie&max=100&columns=12">
</a>

## Star history

<a href="https://www.star-history.com/#Drilmo/Helie&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=Drilmo/Helie&type=Date&theme=dark">
    <img alt="Helie's GitHub stars over time" src="https://api.star-history.com/svg?repos=Drilmo/Helie&type=Date" width="600">
  </picture>
</a>

## License

Copyright (C) 2026 Drilmo.

Helie is free software, released under the [GNU Affero General Public License, version 3](https://github.com/Drilmo/Helie/blob/main/LICENSE) (AGPL-3.0). You
can use it, study it, modify it and share it. If you distribute a modified version, or let people use one over a
network, you must publish its source code under the same license.

Helie is an independent project. It is not affiliated with, endorsed by or sponsored by Anthropic, nor by the
authors of claude-swap. Claude and Claude Code are trademarks of Anthropic.
