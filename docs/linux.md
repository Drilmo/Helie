# Helie on Linux

Helie is designed and tested on macOS. It also runs on Linux, with systemd user units taking the
place of launchd for automatic start. This page lists what a first run on Linux showed, what was
fixed for it, and what still does not work there.

## A first run with AUTOSTART=off

The installer expects a git project folder, `git`, Python 3.9 or newer, the GitHub CLI and Claude
Code. On a throwaway `HOME`, with `claude`, `gh`, `cswap` and `tailscale` replaced by small fakes
first on `PATH` (see "Testing the installer safely" in [CONTRIBUTING.md](../CONTRIBUTING.md)):

```sh
HOME=/tmp/helie-home AUTOSTART=off FRONT=off bash install-coordinator.sh
```

That first run completed unchanged: agents, workflow, `coord/` scripts, front data and the language
file were all written, and the whole test suite (`python3 -m unittest discover -s tests`) passes on
Linux. What it exposed is below, in the order it mattered for starting the front and the supervisor.

## Automatic start: systemd user units

With `AUTOSTART=on`, the first `start` of the front (`coord/front.sh start`) or of a project's
supervisor (`coord/watch.sh start`) registers the service for the next login, like the launchd
registration on macOS:

| | macOS | Linux |
|---|---|---|
| Front | `~/Library/LaunchAgents/com.claude-coord.front.plist` | `~/.config/systemd/user/com.claude-coord.front.service` (`$XDG_CONFIG_HOME` when set) |
| Supervisor | `~/Library/LaunchAgents/com.claude-coord.watch.<project>.plist` | `~/.config/systemd/user/com.claude-coord.watch.<project>.service` |

The unit runs `front.sh run` or `watch.sh run` in the foreground, restarts it on failure
(`Restart=always`, `RestartSec=30`, the counterpart of launchd `KeepAlive` and its throttle), keeps
the `PATH` of the terminal that ran `start`, and appends output to the same log file as a plain
start (`front.log`, `watch.log`). `status` reports the registration as active, `restart` goes
through the user manager, and `stop` disables the unit and removes the file, so nothing starts at
login afterwards. A unit left by another installation (another project of the same name, another
front) is never touched, on either system.

Two conditions on Linux. First, the commands go through `systemctl --user`, so a user manager must
be reachable from the session (a normal graphical or SSH login session is enough; a container
without a bus is not). When registration fails, Helie says so and falls back to a plain start
without automatic restart, as it does when launchd refuses. Second, a user unit starts at login by
default and stops when the last session ends. To keep the front and supervisors running between
logins, enable lingering once: `loginctl enable-linger "$USER"`.

If the user manager cannot be reached, both scripts still start the front and the supervisor as
plain detached processes, and `status` shows the automatic restart as inactive.

## What still does not work on Linux

Dictation uses `macparakeet-cli`, a macOS tool (local transcription, nothing leaves the machine).
There is no Linux transcriber wired in: without the tool the dictation button is simply absent from
the thread, and an audio upload gets a "not found on this machine" answer. The rest of the front is
unaffected.

The second notification channel, an iMessage sent through the Messages app, is macOS only
(`osascript`). On Linux, sending one reports that iMessage can only be sent from macOS and points
at the website notifications, which are the ones to use there. The settings page stays visible;
turning iMessage on and sending the test just gets that answer.

The supervisor keeps a Mac awake while it runs (`caffeinate`, macOS only). On Linux that call is
skipped: the supervisor runs, but the machine can still sleep. Holding sleep on Linux would mean
`systemd-inhibit`, which the systemd unit does not do today.

Some texts still say "this Mac" where they mean "this machine" (for instance the claude-swap
messages). They are cosmetic, and changing them is a separate sweep.

Paths with a space or a `%` in them are the usual weak spot of unit files: arguments of
`ExecStart` are quoted and `%` is doubled, but a `WorkingDirectory` or log path with a space can
make systemd refuse the unit. Registration then fails and Helie falls back to a plain start, with
the message above. The installer's existing warning about a project path containing a space still
applies.

## Language detection

With no `HELIE_LANG` and no `lang` file yet, the Mac's first preferred language used to be read
with `defaults read`. That command does not exist on Linux, so detection quietly fell back to
English. Linux now reads `LANGUAGE`, then `LC_ALL`, then `LANG` (the unit passes the `LANG` of the
terminal that ran `start`, like the plist passes its environment). macOS detection is unchanged.

## How this was verified

`tests/test_linux.py` runs the supervisor's `start`, `status` and `stop` against a fake
`systemctl --user` that really starts the service from the unit file it wrote, and checks the unit
content, the plain start with `AUTOSTART=off`, the iMessage refusal and the language detection. The
generated units also pass `systemd-analyze verify` when that tool is present. No test here needs a
real systemd user session, reaches the network, or starts a real Claude session.
