# Security

## Reporting a problem
Please report security issues privately using GitHub's "Report a vulnerability" (Security tab of this repository), not in a public issue. Include steps to reproduce and your version (`python server.py --version`).

## Design notes
- The server binds to **127.0.0.1 by default**: only this PC can reach the page and, through it, your model.
- It checks the `Host` and `Origin` headers on loopback binds to resist DNS-rebinding and cross-site requests.
- **Do not use `--host 0.0.0.0`** (or any non-loopback address) unless you understand the effect: anyone on your network could then use your model and read your token counts. The server prints a warning when you do. There is no login.
- Proxy mode (`/v1`) forwards your apps' requests and auth headers to your model unchanged; other websites cannot call it (Origin check), and prompt text is never stored or logged.
- The only outside network call is the optional once-a-day update check (turn off with `BRAIN_NO_UPDATE_CHECK=1`). It never downloads or runs code. `--update` only checks out a release tag when you ask.
- If your endpoint needs an API key, set it with the `BRAIN_API_KEY` environment variable; it is never written to disk by this project.
- Questions are not stored. Only token counts are saved, in `tokens.json`.
