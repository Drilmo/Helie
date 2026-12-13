# Security

Helie drives Claude Code sessions that edit code, run commands and open pull requests. A vulnerability can
therefore have real effects on your machine and your repositories.

## Reporting a vulnerability

Do not disclose it in a public issue. Use **Security → Report a vulnerability** on the repository's GitHub page:
the report stays private. Describe what happens, how to reproduce it and what you observed.

## What the front protects, and how

- It listens on `127.0.0.1` only. It is published through `tailscale serve`, reserved for your Tailscale network;
  it never uses Tailscale Funnel and is never published on the Internet.
- A request addressed to a host name other than this Mac or its Tailscale name is refused.
- Only the Mac's owner can act: from the Mac itself, or over Tailscale with the owner's Tailscale account. The
  other members of the network can only read.
- Every form carries a token specific to the installation, kept in `~/.claude-coord/_front/` (readable by you
  only). `FRONT_ACTIONS=off` puts the front back in read-only mode.
- Sessions work in the permission mode chosen at installation (`auto` by default, or `acceptEdits`), with the
  deny rules of `coord/child-settings.json`. `bypassPermissions` removes every request and the automatic check:
  at your own risk.
- Dictation (`macparakeet-cli`) and the knowledge base (SQLite, Ollama) run on the machine.
- Notifications go through the browser's push service (Apple's for an iPhone), which only sees an encrypted block
  (RFC 8291). This encryption is written in pure Python, checked against the RFC's example, without a constant-time
  guarantee: it is only used for the text of notifications.
