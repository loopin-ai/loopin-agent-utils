# Releasing the kit and moving agents to it

The kit is consumed by **git tag**, never by branch, so an agent changes only when its owner bumps the tag.

## What a change touches
- `loopin_agent/` (Python), `frontend/` (React), `README.md`, `plugins/loopin/` (this skill, shipped as a Claude Code plugin).
- Versions live in **three** places that must match each release: `pyproject.toml`, `package.json` and
  `plugins/loopin/.claude-plugin/plugin.json` (`version`). Bump all three for any release (a Python-only or frontend-only change
  still gets one tag). The plugin's `version` is what makes people receive a changed skill: if it is not bumped, installed copies
  stay as they were. Do not also set `version` on the marketplace entry (validation reports a mismatch).

## Release steps
1. Make the change; update the README (and this skill if behaviour or guidance changed).
2. Verify: the kit has no suite of its own in this repo, so verify through an agent: `manage.py check`, the agent's
   backend tests (`stub_access`), the agent's frontend typecheck, and for UI changes a quick browser check.
3. Bump the version in `pyproject.toml`, `package.json` and `plugins/loopin/.claude-plugin/plugin.json`, and run
   `claude plugin validate .` from the repo root.
4. Commit, tag, push both: `git tag vX.Y.Z && git push origin main vX.Y.Z`.
   Never move or re-point an existing tag; agents may already be pinned to it. Fix forward with a new tag.

## Moving an agent to a new version
- Backend: change the pin in `requirements.txt` (`...git@vX.Y.Z`). A backend pin change usually triggers the agent's
  deploy, so do it deliberately.
- Frontend: change the tag in `package.json`, refresh the lockfile so `resolved` points at the tag's commit
  (`npm install --package-lock-only` can leave the old commit; check `package-lock.json` and fix the hash if so), then
  `npm ci` and typecheck.
- Python and frontend pins may differ if a release changed only one side, but keep them in step when you can.
- Read the release's README changes; breaking changes are called out there. Copy the updated skill folder too.

## Installing this skill (the Claude Code plugin)

The repo is a plugin marketplace (`loopin-ai`) with one plugin (`loopin`). Install, in Claude Code:
```
/plugin marketplace add loopin-ai/loopin-agent-utils
/plugin install loopin@loopin-ai
```
For a whole agent repo, run `claude plugin marketplace add loopin-ai/loopin-agent-utils --scope project` once and commit the
`.claude/settings.json` it writes. Updates arrive when `plugin.json`'s `version` changes: `/plugin marketplace update loopin-ai`,
or turn on auto-update for the marketplace in `/plugin`. A private repository needs the person's git credentials
(`gh auth login`, `gh auth setup-git` on GitHub).
