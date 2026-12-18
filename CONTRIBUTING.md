# Contributing

Thanks for helping. Keep it small and friendly.

## Run the tests
```
python tests/run_tests.py
```
No installs needed: it starts a fake model backend and the server on 127.0.0.1. CI runs the same on Python 3.11 and 3.13, Ubuntu and Windows.

## Rules
- **Standard library only** for `server.py` and tests. No pip dependencies, no build step, no frontend framework.
- Everything stays local: no new outside network calls. The daily update check is the only one; do not add more.
- Never store or log prompt text.
- Keep claims honest: savings are an estimate; region labels are a light guess.

## Pull request flow
1. Fork, branch from `main`, make one focused change.
2. Add or update a test when behaviour changes.
3. Add a line under `## [Unreleased]` in `CHANGELOG.md`.
4. Open a PR and fill in the template. CI must pass.

## Releases (maintainers)
Bump `VERSION`, move the Unreleased notes under a new `## [X.Y.Z] - date` heading, merge, then tag `vX.Y.Z` and push the tag. The release workflow checks the tag matches `VERSION` and publishes the release.
