# kimbiseo — Fly.io deploy

Production hosting for the kimbiseo Slack bot. **Single-tenant**, always-on,
Singapore region. Setup is one-time; subsequent deploys are `fly deploy`.

## Prerequisites

- [Fly.io account](https://fly.io/app/sign-up) with billing card on file
  (Hobby tier is ~$5–10/mo for this workload).
- Fly CLI installed and authenticated:
  ```powershell
  iwr https://fly.io/install.ps1 -useb | iex   # Windows PowerShell
  fly auth login
  ```
- This repo with current `.env` working locally (so we know secrets are valid
  before deploy time).

## One-time bootstrap

Run these from the repo root, in order. **Each step assumes the previous succeeded.**

### 1. Scaffold the Fly app

```powershell
fly launch --no-deploy --copy-config --name kimbiseo --region sin
```

- `--no-deploy`: skip the auto-deploy on launch (we need to set secrets and create the volume first)
- `--copy-config`: use the committed `fly.toml` instead of regenerating
- `--name kimbiseo`: pick a global Fly app name. If `kimbiseo` is taken, append your initials: `kimbiseo-nam`. Update `app = "..."` in `fly.toml` to match.
- `--region sin`: Singapore — ~70 ms RTT to Korea

### 2. Create the persistent volume

```powershell
fly volumes create kimbiseo_data --region sin --size 1
```

- 1 GB is plenty for the SQLite JobQueue + a year of state. Resize later with `fly volumes extend`.

### 3. Bake the company deck PPTX/PDF into the image

The RFP pipeline needs `KIMBISEO_COMPANY_DECK_PATH` to point at the TheKIE
company-introduction deck. On your laptop it's at a Windows path; on Fly we
ship it inside the image. **The deck is internal data, not a secret like an
API key — baking is fine.**

```powershell
mkdir refs
copy "C:\Users\Nam\Downloads\PDFs\(주식회사 더키) 2025 회사소개서.pdf" refs/company_deck.pdf
echo "refs/" >> .gitignore
```

The `.gitignore` line keeps the deck out of source control. The
`.dockerignore` already lets `refs/` ship to the image.

### 4. Set secrets

Replace every placeholder with the actual value from your local `.env`:

```powershell
fly secrets set `
  SLACK_BOT_TOKEN=xoxb-... `
  SLACK_APP_TOKEN=xapp-... `
  SLACK_SIGNING_SECRET=... `
  ANTHROPIC_API_KEY=sk-ant-... `
  NOTION_API_KEY=ntn_... `
  DATA_GO_KR_API_KEY=... `
  KIMBISEO_ENABLE_RFP_MODE=1 `
  KIMBISEO_ENABLE_RFP_WRITER_MODE=0 `
  KIMBISEO_COMPANY_DECK_PATH=/app/refs/company_deck.pdf `
  KIMBISEO_OUTPUT_EXTENSION=.hwp
```

**Skipped on purpose:**
- `FIGMA_MCP_TOKEN` — current value fails MCP auth; defer until OAuth token works
- `FIGMA_ACCESS_TOKEN` — optional REST-read; add later if anyone uses `figma_get_file` from Slack
- `EXA_API_KEY`, `MANUS_*`, `KIMBISEO_DRAFTS_PARENT_PAGE_ID`, `KIMBISEO_ENABLE_NOTION_KB_BACKUP` — empty/unused
- `KIMBISEO_ENABLE_CC_DELEGATE` — already set to `0` in `fly.toml`; `claude` CLI isn't in the container anyway

Verify with `fly secrets list` (shows names + digests, never values).

### 5. First deploy

```powershell
fly deploy
```

This builds the image, pushes to Fly's registry, and starts a machine. First
build takes 3–5 min (pulls `python:3.11-slim`, installs all wheels).
Subsequent deploys are faster (layer cache).

### 6. Verify the bot is live

```powershell
fly logs
```

You should see, within ~30 seconds of the deploy completing:

```
slack_bolt.App: A new session has been established (session id: ...)
slack_bolt.App: Bolt app is running!
slack_bolt.App: Starting to receive messages from a new connection (session id: ...)
```

Then DM the bot from Slack: `안녕`. If you get a Korean greeting back, deploy succeeded.

## Routine operations

| Goal | Command |
|---|---|
| Push a code change | `fly deploy` |
| Tail live logs | `fly logs` |
| SSH into the running machine | `fly ssh console` |
| Restart the bot (e.g. after editing a secret) | `fly machine restart` |
| Scale memory (if OOM) | `fly scale memory 1024` |
| Check status | `fly status` |
| List secrets (names only) | `fly secrets list` |
| Add/change a secret | `fly secrets set KEY=value` |
| Remove a secret | `fly secrets unset KEY` |

## Rolling back a bad deploy

```powershell
fly releases                      # list recent releases
fly releases rollback <version>   # roll back to a known-good version
```

## Local development unchanged

Nothing about Fly affects local dev. Continue running `.venv/Scripts/python.exe app.py` on your laptop for testing. Only deployed code runs in Fly.

## Cost expectation

- VM: `shared-cpu-1x@512mb` ~ $3.19/mo if 24/7
- Volume: 1 GB ~ $0.15/mo
- Outbound bandwidth: ≪ $1/mo for a Slack bot
- **Total: ~$4–5/mo** at the current single-machine config.

Scale up only when:
- You see OOM in logs (bump memory to 1024 MB)
- You hit Anthropic rate limits and want parallel workers (requires migrating to HTTP transport + multiple machines — non-trivial)

## Known limitations of this setup

| Limitation | Severity | When to fix |
|---|---|---|
| Single machine = ~30 s downtime per deploy | Low | Migrate to HTTP transport + zero-downtime deploys when team frustration justifies it |
| In-memory STORE is wiped on every deploy | Medium | Move `ThreadStateStore` to a SQLite adapter when the team starts losing thread context across deploys |
| No durable per-user conversation history | Medium | Same — covered by the STORE migration |
| Figma MCP write tools disabled | Low | Either get a valid Figma MCP OAuth token, OR build `KIMBISEO_ENABLE_CC_DELEGATE` path (next planned feature) |
| HWP upload requires `pyhwp` (added in Dockerfile) — not in `requirements.txt` | None on Fly | Add `pyhwp` to `requirements.txt` for local-dev parity (see below) |

## Recommended local-dev parity fix

Append `pyhwp` to `requirements.txt` so local dev matches the deployed image:

```powershell
echo "pyhwp>=0.1.1  # binary .hwp intake (extract_hwp.py)" >> requirements.txt
.venv\Scripts\python.exe -m pip install pyhwp
```

Otherwise local HWP uploads will fail with `ModuleNotFoundError: hwp5txt`.
