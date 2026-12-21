# Security

Helie drives Claude Code sessions that edit code, run commands and open pull requests. A vulnerability can
therefore have real effects on your machine and your repositories.

## Reporting a vulnerability

Do not disclose it in a public issue. Use **Security → Report a vulnerability** on the repository's GitHub page:
the report stays private. Describe what happens, how to reproduce it and what you observed.

## What the front protects, and how

- It listens on `127.0.0.1` only. It is published through `tailscale serve`, reserved for your Tailscale network;
  it never uses Tailscale Funnel and is never published on the Internet.
- A request addressed to a host name other than this computer or its Tailscale name is refused.
- Only the owner can act: from the computer itself, or over Tailscale with the owner's Tailscale account. The
  other members of the network can only read.
- Shared computer, Linux: a local connection from another user account is refused before the request is read, for
  every page. Root is accepted (`tailscaled` runs as root), so another local proxy running under its own account is
  refused. On WSL, a connection that Linux cannot attribute to any account (Windows with mirrored networking) is
  accepted. When Linux's table of connections cannot be read, the connection is refused; only on a system that has no
  such table at all (no `/proc/net/tcp`) are connections accepted without this check.
- The front cannot tell you from a relay you run yourself: on a shared computer, do not forward its port to another
  local port (`socat`, a development server, `ssh -L` towards this same computer, a published container port). Every
  account could reach that port, and would be taken for you.
- Shared computer, macOS: **not protected yet**. Any account with an open session can read the front and act as you.
  Do not run the front on a Mac shared by several open sessions.
- Tailscale identifies a computer, not a user account: another account of your computer that opens the published
  Tailscale address can be seen as you. The protection above does not cover it.
- Every form carries a token specific to the installation, kept in `~/.claude-coord/_front/` (readable by you
  only). `FRONT_ACTIONS=off` puts the front back in read-only mode.
- Sessions work in the permission mode chosen at installation (`auto` by default, or `acceptEdits`), with the
  deny rules of `coord/child-settings.json`. `bypassPermissions` removes every request and the automatic check:
  at your own risk.
- Dictation (`macparakeet-cli`) and the knowledge base (SQLite, Ollama) run on the machine.
- Notifications go through the browser's push service (Apple's for an iPhone), which only sees an encrypted block
  (RFC 8291). This encryption is written in pure Python, checked against the RFC's example, without a constant-time
  guarantee: it is only used for the text of notifications.
