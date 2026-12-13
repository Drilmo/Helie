# Changelog

All notable changes to this project are written here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- The installer no longer carries copies of the programs: it reads the files it installs from the Helie folder.
  It went from 29,000 lines to about 1,100, and each program or template is edited once, in its own file. The files
  written into each project (the `coord/` scripts, the agents and the workflow) are now in `templates/`.
  The installer no longer runs on its own: keep the Helie folder whole, and run `~/Helie/install-coordinator.sh`
  from your project's folder.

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

[0.1.0]: https://github.com/Drilmo/Helie/releases/tag/v0.1.0
