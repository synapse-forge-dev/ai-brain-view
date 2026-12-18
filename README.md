# ai-brain-view

[![test](https://github.com/synapse-forge-dev/ai-brain-view/actions/workflows/test.yml/badge.svg)](https://github.com/synapse-forge-dev/ai-brain-view/actions/workflows/test.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A glowing brain for your local AI. Ask your model a question and watch the brain light up while it answers, then see what your local model saved you compared with a paid API.

![screenshot](docs/screenshot.png)

- **Brain page** that fires whenever your AI is thinking: questions typed on the page, requests from your other apps (via the built-in proxy), or just "the model is busy".
- **"<MODEL> SAVED YOU $X" card**: tokens your model processed, priced at a paid API's rate.
- Works with anything that speaks the OpenAI chat API: llama.cpp `llama-server`, Ollama, LM Studio.
- Python 3.11+, standard library only. Nothing to install.

## Quick start

1. Start your model's server (pick one):
   - **llama.cpp:** `llama-server -m your-model.gguf --port 8080`
   - **Ollama:** `ollama serve` (and `ollama pull <model>`)
   - **LM Studio:** load a model, open the Developer tab, start the server
2. Point the kit at it and run:
   ```
   python server.py                                   # llama.cpp default (http://127.0.0.1:8080/v1)
   BRAIN_API=http://127.0.0.1:11434/v1 BRAIN_MODEL=llama3.2 python server.py   # Ollama
   BRAIN_API=http://127.0.0.1:1234/v1 BRAIN_MODEL=<model id> python server.py  # LM Studio
   ```
   On Windows PowerShell: `$env:BRAIN_API="http://127.0.0.1:11434/v1"; python server.py`
3. Open <http://127.0.0.1:8777> and ask something.

Ollama and LM Studio need a model name (`BRAIN_MODEL`); llama-server does not.

## Make the brain fire for all your apps

Point any app that talks to your model (Open WebUI, scripts, agents, IDE plugins) at this server instead:

```
http://127.0.0.1:8777/v1
```

It passes `/v1/*` (chat/completions, completions, models, streaming or not) straight through to your model, unchanged, including your auth headers, and the brain lights up token by token while the answer streams. Prompt text is never written to disk; only token counts are kept.

No setup possible? The **activity watch** polls your backend once a second (llama.cpp `/slots`, Ollama `/api/ps`) and shows a calm generic "thinking" pulse whenever it is busy, even for traffic that did not go through this server. It shows no word-by-word detail and cannot tell what the request was about. Disable with `--no-watch`. For Ollama it notices activity indirectly (its keep-alive timer moves), so treat it as approximate.

## How it works

```
 your apps  --->  /v1/*  --+
 (WebUI, scripts, IDEs)    |     +-----------+   OpenAI-style HTTP   +-------------------+
 chat box on the page ---> /ask -->| server.py |---------------------->| your local model  |
                           |     | 127.0.0.1 |<----------------------| llama.cpp/Ollama/ |
 browser page <---- /events (SSE) -|           |   streamed tokens     | LM Studio         |
 (brain + savings card)    +-----------------+-+                       +-------------------+
                                             |
    token counting: the reply's `usage` numbers (or ~4 chars/token if none)  --> tokens.json --> savings card
                    optional: llama-server log (--llama-log)                  --> tokens.json
```

## What the brain shows

- **Region**: six general categories (Knowledge, Reasoning, Language, Code, Creativity, Planning). The server picks one with a light keyword guess from the latest user message. It is a guess for looks, not real brain regions and not a scan of the model's internals. Edit `REGION_RULES` in `server.py` to tune it.
- **Heat**: how sure the model was of each word (its token probability) when logprobs are available: always for the chat box (when the backend supports them), and for proxied apps that request them. Otherwise the glow is steady.
- **Idle**: a calm resting brain, the savings card and the time of the last activity.
- **Thinking models**: reasoning tokens light the brain too, but are not shown.

## How the savings are counted (an estimate)

The kit adds up the tokens your model processed: prompt tokens in, generated tokens out. It reads the `usage` numbers your backend returns (for streamed replies from apps, the client must ask for them with `stream_options`; otherwise it estimates about 4 characters per token). The dollar figure is `in x price_in + out x price_out` using the rates in `prices.json`.

It is an **estimate** of avoided API charges: real bills depend on caching, batching, tool use, rounding and plan discounts, and a paid model may answer differently. Edit `prices.json` to compare against any model you like.

Want background jobs counted too (scripts, other apps hitting the same server)? Run llama-server with its output saved to a file and add `--llama-log`:

```
llama-server -m model.gguf --port 8080 > server.log 2>&1
python server.py --llama-log server.log
```

The log mode reads llama-server's timing lines every few seconds and handles log restarts. In this mode the log counts everything (including page questions), so nothing is counted twice.

## Config

| Flag | Env var | Default | Meaning |
|---|---|---|---|
| `--api` | `BRAIN_API` | `http://127.0.0.1:8080/v1` | OpenAI-compatible base URL |
| `--model` | `BRAIN_MODEL` | (none) | Model name sent to the backend |
| `--name` | `BRAIN_NAME` | model name, else "Your AI" | Name on the savings card |
| (none) | `BRAIN_API_KEY` | (none) | Bearer key, if your endpoint wants one |
| `--llama-log` | `BRAIN_LLAMA_LOG` | (none) | llama-server log to count |
| `--port` | | `8777` | Page port |
| `--host` | | `127.0.0.1` | Bind address. Keep it local unless you know why not |
| `--no-update-check` | `BRAIN_NO_UPDATE_CHECK=1` | check on | Skip the daily update check |
| `--update` | | | Update this folder, then exit |
| `--data` | `BRAIN_DATA` | `tokens.json` here | Where counts are kept |

`prices.json` holds the compare price (default: Claude Sonnet 5.5, $2 in / $10 out per million tokens, from platform.claude.com/docs/en/about-claude/pricing, 2026-12-18). Prices change; check the source and edit.

## Updating

**Releases & updates.** Releases are tagged `vX.Y.Z` on the [Releases page](https://github.com/synapse-forge-dev/ai-brain-view/releases). To hear about new ones: Watch > Custom > Releases. The page also shows a calm "Update available" line when a newer release exists. To update:

```
python server.py --update
```

If this folder is a git clone, it finds the newest release tag, shows the commits and changelog entry, and checks out that release (never the unreleased tip of `main`; git will say "detached HEAD", which is expected). Otherwise it prints the download link; replace the program files and keep your own files. Updates never run by themselves and never download anything automatically.

Your settings live in files updates do not overwrite (they are git-ignored): `config.local.json` (overrides `config.json`, e.g. `{"update_check": false}`), `prices.local.json` (overrides `prices.json`, same format), and `tokens.json` (your counts). Copy `prices.json` to `prices.local.json` to change the compare price without git conflicts. See `CHANGELOG.md` for what changed.

## Privacy

Everything runs on your PC. The server listens on 127.0.0.1 only, talks to the endpoint you configure, keeps counts in a local `tokens.json`, and sends no analytics. Proxied requests go only to your configured endpoint; their text is never stored. Nothing about your questions is saved.

There is exactly **one** outside call: once a day (at most) the server asks GitHub's public "latest release" API whether a newer version exists. It sends no data about you and never downloads or runs anything. Turn it off with `BRAIN_NO_UPDATE_CHECK=1`, `--no-update-check`, or `"update_check": false` in `config.local.json`. Until `update_repo` in `config.json` is set to a real repo, no check is made.

## Tests

`python tests/run_tests.py` starts a fake backend and the server, asks one question, checks the streamed text and token counts, the log parser and the update check (against a fake release feed). CI runs it on Python 3.11 and 3.13, Ubuntu and Windows. `tests/screenshot.cjs` takes the screenshot (needs Node and Chrome).

## Security

See `SECURITY.md`.

## License

MIT, see `LICENSE`. The brain art is original to this project.
