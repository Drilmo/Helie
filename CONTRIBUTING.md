# Contributing to Helie

Thank you for wanting to help. This page tells you how the project is organised and what to run before you open a
pull request.

## Scope

Helie runs on macOS, and on Linux in beta. Automatic start goes through launchd and dictation uses a Mac tool, so
both are macOS only for now. For a larger change to the Linux support, open an issue first so that we can agree on
the approach.

## Requirements

- **Python 3.9 or newer**, standard library only. The project has no dependency and must keep none. Do not add one,
  not even for tests.
- **git**.
- **bash**.

## How the code is organized

| File | Role |
|---|---|
| `helie/` | the `helie` command (`init`, `version`, `upgrade`, `refresh`, `front`) and the package's entry point |
| `pyproject.toml`, `VERSION` | the PyPI package, and its version (the only place where it is written) |
| `install-coordinator.sh` | the installer: it puts the programs below and the files of `templates/` in place |
| `front.py`, `ui.py` | the front's server and its pages (HTML rendered on the server, no framework) |
| `front.sh` | start, stop and Tailscale publication of the front |
| `service.sh` | Linux: the `systemd --user` units and sleep prevention, loaded by `front.sh` and `coord/watch.sh` |
| `stats.py`, `codestats.py` | statistics: tokens and CI, then lines of code, languages and contributors |
| `accounts.py`, `autoswitch.py` | Claude accounts (through claude-swap) and the automatic switch |
| `memfile.py`, `kb` | the project memory and the knowledge base |
| `planning.py`, `planmcp.py`, `customview.py` | scheduled tasks, plan tool (MCP), progress view |
| `webpush.py` | notifications (Web Push, RFC 8291 and 8292) |
| `i18n.py`, `i18n.sh`, `locales/` | the language of every text shown to users ([docs/i18n.md](docs/i18n.md)) |
| `templates/` | what the installer writes into each project: the `coord/` scripts, the agents and the workflow |
| `scripts/` | development tools: the translation check and merge, the package check |
| `tests/` | the tests (standard library `unittest`) |

Many internal comments are still in French. Translating them to English is welcome, one file per pull request.

## The installer and its files

The installer carries no copies: it reads every file it installs from its own folder, `SRC`. The list of these
files is `HELIE_FILES`, at the top of `install-coordinator.sh`. Edit each program or template once, in its own file.

To add a file that the installer writes into each project:

1. put it in `templates/` (`templates/coord/` for a project command);
2. add it to `HELIE_FILES`;
3. install it with `tool` (replaced at each installation) or `put` (never overwritten: if it differs, the new
   version is written next to it, with `.new` at the end).

`tool` and `put` pass each file through `render`, which replaces `@@EFFORT_PLANNER@@`, `@@EFFORT_EDITOR@@`,
`@@EFFORT_SCOUT@@` and `@@MAX_CHILDREN@@` with the profile's settings. Only the templates may contain them.
`tests/test_installer_files.py` checks the list and the files.

The front keeps a copy of the installer and of its files next to it, in `~/.claude-coord/_bin/`, and runs that
copy when you add a project from the front.

## The text rule

- Code is written in English.
- Every text shown to users goes through `_()` in Python, or `t` in shell scripts.
- French translations go in `locales/fr.json`. Add them by merging a JSON fragment:

  ```sh
  python3 scripts/i18n_merge.py fragment.json
  ```

  Never rewrite the catalog by hand with another JSON format: the merge script keeps the file format stable, and
  your diff stays small.
- This check must pass:

  ```sh
  python3 scripts/i18n_check.py --strict
  ```

The full rules (translating at display time, identifiers stored on disk, plurals, numbers and dates, glossary) are
in [docs/i18n.md](docs/i18n.md). Read it before you touch a user-facing text.

## Checks to run before a pull request

```sh
python3 scripts/i18n_check.py --strict           # every text shown to users is translated
python3 -m unittest discover -s tests            # no dependency
for f in install-coordinator.sh front.sh i18n.sh service.sh templates/coord/*.sh; do bash -n "$f"; done  # shell syntax
```

The last one catches shell syntax errors in the installer and in the scripts. `bash -n` checks only the first file
it is given, hence the loop.

Test on Python 3.9, the one that ships with macOS, and on a recent Python too when you can. CI runs both.

Linux is tested too: the shell scripts must work with the bash 3.2 and the BSD tools of macOS and with the GNU tools
of Linux. If you change a script or call a system command, run the tests on both when you can (a container is enough
for Linux). The test of
real `systemd --user` units runs only with `HELIE_TEST_SYSTEMD=1` (CI sets it on Ubuntu); its unit has a name of its
own and runs a stand-in program. CI also
builds the package and checks it (`scripts/check_package.py`): every file the installer reads must be in it.

## The package and releases

The package `helie` on PyPI holds the `helie` command and, inside it, the Helie folder as the installer reads it: the
wheel maps the files of this repository under `helie/` (`[tool.hatch.build.targets.wheel.force-include]` in
`pyproject.toml`). A file added to `HELIE_FILES` is added there too; `tests/test_package.py` checks it.

To try the package:

```sh
uv build                                       # dist/helie-X.Y.Z.tar.gz and dist/helie-X.Y.Z-py3-none-any.whl
python3 scripts/check_package.py "dist/helie-$(cat VERSION)-py3-none-any.whl"
```

To install it, follow the rules of [Testing the installer safely](#testing-the-installer-safely): a temporary
`HOME`, and `UV_TOOL_DIR` and `UV_TOOL_BIN_DIR` (or `PIPX_HOME` and `PIPX_BIN_DIR`) inside it.

A release, by the maintainer:

1. write the version in `VERSION`; in `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - date` and add its
   link at the bottom (`[X.Y.Z]: https://github.com/Drilmo/Helie/releases/tag/vX.Y.Z`);
2. merge, then push the tag `vX.Y.Z`;
3. `.github/workflows/release.yml` runs the checks, builds the package, publishes it on PyPI and creates the GitHub
   release with the notes of the changelog. If a job fails, run the workflow again: what is already published stays.

PyPI trusts the workflow (trusted publishing): no token is stored. This is set once, on pypi.org, by the owner of
the `helie` project: publisher GitHub, owner `Drilmo`, repository `Helie`, workflow `release.yml`, environment `pypi`.
The repository has an environment named `pypi` (Settings, Environments).

Installed Helies see the new version within a day, in the front and with `helie version --check`.

## Testing the installer safely

Never run the installer against your real home folder. It writes in `~/.claude`, `~/.claude-coord` and
`~/Library/LaunchAgents` (macOS) or `~/.config/systemd/user` (Linux).

Use a throwaway `HOME` and keep everything else off or away from your real setup:

- `HOME` set to a new temporary folder.
- `FRONT=off` and `AUTOSTART=off`, so that nothing starts and nothing registers with launchd or systemd.
- Another `FRONT_PORT` than the default, if a test needs the front.
- Fake `claude`, `gh`, `cswap` and `tailscale` commands, put first on `PATH`. Small scripts that print a fixed
  answer are enough.

Tests must never:

- start a real Claude session;
- send a message to a real session;
- run a real claude-swap command (`cswap switch`, `config set`, `threshold`, `priority`, `auto`).

Those commands change your real accounts and sessions. Replace them with fakes.

## Pull requests

- One topic per pull request.
- Write a short commit message in English, in the imperative: "Fix the merge delay in statistics".
- Add tests for what you change.
- For a change in the front, add screenshots. Make them with invented data: never personal paths or e-mail
  addresses.

## AI-assisted contributions

AI tools are welcome: Helie itself is written with Claude Code. What matters is that a person stands behind each
pull request:

- you have read and understood every line you submit, and you have run the checks above yourself;
- you fill in the pull request template, including the license agreement;
- you answer questions and follow up on the review yourself.

Pull requests opened in bulk by an automated agent, with no person who reviewed them, are closed without review.

## Other channels

- Security reports follow [SECURITY.md](SECURITY.md). Never open a public issue for a vulnerability.
- Issues labelled `good first issue` are a good place to start.
- French is welcome in issues.

## License

Helie is released under the [GNU Affero General Public License, version 3](LICENSE).

By contributing, you agree to two things:

- your contribution is distributed to everyone under the AGPL-3.0, as part of Helie;
- you grant Drilmo, the maintainer, a perpetual, worldwide, non-exclusive, royalty-free and irrevocable license to
  use, modify, distribute and sublicense your contribution, including under other license terms.

The second point lets the maintainer keep the project consistent, for example by offering it under other terms
when needed, without having to find every past contributor. You keep the copyright of your contribution, and you
confirm that you have the right to contribute it.
