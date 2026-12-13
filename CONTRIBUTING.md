# Contributing to Helie

Thank you for wanting to help. This page tells you how the project is organised and what to run before you open a
pull request.

## Scope

Helie runs on macOS only today: automatic start goes through launchd, and dictation uses a Mac tool. Support for
Linux would be welcome. Help wanted: if you want to try, open an issue first so that we can agree on the approach.

## Requirements

- **Python 3.9 or newer**, standard library only. The project has no dependency and must keep none. Do not add one,
  not even for tests.
- **git**.
- **bash**.

## How the code is organized

| File | Role |
|---|---|
| `install-coordinator.sh` | the installer; it carries a copy of each program below |
| `front.py`, `ui.py` | the front's server and its pages (HTML rendered on the server, no framework) |
| `front.sh` | start, stop and Tailscale publication of the front |
| `stats.py`, `codestats.py` | statistics: tokens and CI, then lines of code, languages and contributors |
| `accounts.py`, `autoswitch.py` | Claude accounts (through claude-swap) and the automatic switch |
| `memfile.py`, `kb` | the project memory and the knowledge base |
| `planning.py`, `planmcp.py`, `customview.py` | scheduled tasks, plan tool (MCP), progress view |
| `webpush.py` | notifications (Web Push, RFC 8291 and 8292) |
| `i18n.py`, `i18n.sh`, `locales/` | the language of every text shown to users ([docs/i18n.md](docs/i18n.md)) |
| `scripts/` | development tools: the mirror check, the translation check and merge |
| `tests/` | the tests (standard library `unittest`) |

Many internal comments are still in French. Translating them to English is welcome, one file per pull request.

## The mirror rule

Each program exists twice: its own file, and its copy embedded in `install-coordinator.sh`. The installer is
self-contained, so the two must stay identical.

After you edit a program, copy it into the installer, then check:

```sh
python3 scripts/mirror.py sync . front.py ui.py   # the files you changed
python3 scripts/mirror.py check .                # everything must be "identical"
```

Some programs exist only inside the installer and are edited there: `session-context.py`, the `coord/*.sh` scripts,
`overview.py`, and others. They have no file of their own, so `scripts/mirror.py` does not know them.

## The text rule

- Code is written in English.
- Every text shown to users goes through `_()` in Python, or `t` in shell scripts.
- French translations go in `locales/fr.json`. Add them by merging a JSON fragment:

  ```sh
  python3 scripts/i18n_merge.py fragment.json
  python3 scripts/mirror.py sync . locales/fr.json   # the installer carries a copy of the catalog too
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
python3 scripts/mirror.py check .                # everything must be "identical"
python3 scripts/i18n_check.py --strict           # every text shown to users is translated
python3 -m unittest discover -s tests            # no dependency
for f in install-coordinator.sh front.sh i18n.sh; do bash -n "$f"; done  # shell syntax
```

The last one catches shell syntax errors in the installer and in the scripts. `bash -n` checks only the first file
it is given, hence the loop.

Test on Python 3.9, the one that ships with macOS, and on a recent Python too when you can. CI runs both.

## Testing the installer safely

Never run the installer against your real home folder. It writes in `~/.claude`, `~/.claude-coord` and
`~/Library/LaunchAgents`.

Use a throwaway `HOME` and keep everything else off or away from your real setup:

- `HOME` set to a new temporary folder.
- `FRONT=off` and `AUTOSTART=off`, so that nothing starts and nothing registers with launchd.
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
