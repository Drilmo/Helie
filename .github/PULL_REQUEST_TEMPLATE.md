## What this changes

<!-- One topic per pull request. Say what and why, in a few lines. -->

## Checklist

- [ ] `python3 scripts/mirror.py check .` shows everything "identical"
- [ ] `python3 scripts/i18n_check.py --strict` passes (texts shown to users go through `_()` or `t`)
- [ ] `python3 -m unittest discover -s tests` passes, with tests for what I changed
- [ ] `for f in install-coordinator.sh front.sh i18n.sh; do bash -n "$f"; done` passes
- [ ] For a change in the front: screenshots attached, made with invented data (no personal paths or e-mail addresses)
- [ ] I reviewed every line of this change myself, and I will answer questions during the review ([AI-assisted contributions](https://github.com/Drilmo/Helie/blob/main/CONTRIBUTING.md#ai-assisted-contributions))
- [ ] I agree to the license terms for contributions in [CONTRIBUTING.md](https://github.com/Drilmo/Helie/blob/main/CONTRIBUTING.md#license)
