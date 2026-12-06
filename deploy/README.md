# Deploying RIF

The pipeline runs in one place and the Streamlit UI in another. The UI can only
read files committed to the repository, so each successful run is published into
`ui_snapshot/` and pushed; the UI has no access to the machine that runs the
pipeline.

The pipeline runs either on **GitHub Actions** (the default, see
[Cloud mode](#cloud-mode-github-actions-no-lab-server)) or on a **lab GPU server**
with systemd timers (sections 1-6). Use one, never both. The UI is hosted on
Streamlit Community Cloud (section 7).

```
push code ──► server timer (6h): git pull ──► run_cycle.py (one stage-slice)
                                                    │ success only
                                                    ▼
                            commit ui_snapshot/ ──► push
                                                    │
                                          hosted Streamlit UI renders it
```

## The weekly cycle

One cycle spans **seven days** and runs as many short invocations, not one long
process:

| Day | Stage | What happens |
|---|---|---|
| 1-2 | `funding` | discover calls, write the validated funding contexts |
| 3-6 | `collect` | the 11 collector agents, continuing across days |
| 7 | `downstream` | relevance gate, synthesis, ideas, proposals (resumable per call) |
| 7 | `report` | close the cycle, write `workflow/cycle_report.json` |

Each invocation does at most one stage-slice and exits. State lives in
`outputs/pipeline_run/cycle-<id>/workflow/cycle_state.json`, so a restart
continues instead of starting over, and finished stages/agents are skipped.

Every stage of a cycle writes the **same run id** (`cycle-<id>`); without that,
normalization would reject evidence collected on an earlier day.

Cycles are **never overwritten**. A new cycle starts once the previous one
completes, after a short cool-down (`RIF_CYCLE_COOLDOWN_MINUTES`, default 3), so
the pipeline keeps working instead of idling out its window. The seven days only
bound an *unfinished* cycle: when its window ends it is marked abandoned and
kept, and the next cycle begins.
`run_cycle.py --prune` *lists* cycles whose calls have all closed; nothing is
deleted until that deletion is explicitly requested.

A failed run pushes nothing, so the UI keeps showing the last good cycle and the
next tick retries.

Paths assume `/opt/rif` and user `rif`.

## Cloud mode (GitHub Actions, no lab server)

`.github/workflows/rif-cycle.yml` runs the same cycle on a GitHub-hosted runner,
daily at 02:17 UTC and on demand (**Actions → RIF cycle (cloud) → Run workflow**):

- checks out `main`, installs the pipeline, starts Ollama on the CPU with
  the `model:` from `config.yaml` (cached between runs). Collection runs without
  the LLM; only the downstream stage calls it, so CPU speed is enough. Groq is the
  fallback when the `GROQ_API_KEY` secret is set.
- `deploy/actions_cycle.sh` advances the cycle slice by slice until it completes,
  then `deploy/publish_snapshot.sh` commits `ui_snapshot/` and pushes it, exactly
  as the lab server does. A failed slice publishes nothing.
- `outputs/` (cycle state, source registry, ledgers) is kept between runs with
  `actions/cache`, so an interrupted cycle resumes on the next run. Logs are
  uploaded as a run artifact for 14 days.
- Every daily cycle refetches every source (`RIF_CYCLE_FORCE_REFRESH=1`). The
  weekly/monthly `fetch_frequency` in `sources/` assumes week-long cycles; with a
  new cycle each day, following it would leave most cycles nearly empty.
- Secrets: `OPENALEX_API_KEY` (recommended), `GROQ_API_KEY` (optional).

Do not run the lab-server timers at the same time: both would push snapshots for
different cycles.

## 1. Prerequisites

```bash
sudo apt update
sudo apt install -y git curl build-essential python3.11 python3.11-venv \
                    libglib2.0-0 libnss3 libnspr4 libdbus-1-3 libatk1.0-0 \
                    libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 libxcomposite1 \
                    libxdamage1 libxfixes3 libxrandr2 libgbm1 libpango-1.0-0 \
                    libcairo2 libasound2 libatspi2.0-0
```

## 2. User, clone, dependencies

> On a private repository the HTTPS clone below cannot prompt for credentials when
> run as the `rif` service account. Do section 4 (deploy key) **first**, then clone
> over SSH: `git clone -b main git@github.com:Giresh-458/research-intelligence-framework.git /opt/rif`

```bash
sudo useradd --system --create-home --shell /bin/bash rif
sudo mkdir -p /opt/rif && sudo chown rif:rif /opt/rif

sudo -u rif git clone -b main https://github.com/Giresh-458/research-intelligence-framework.git /opt/rif
sudo -u rif python3.11 -m venv /opt/rif/.venv
sudo -u rif /opt/rif/.venv/bin/pip install --upgrade pip
sudo -u rif /opt/rif/.venv/bin/pip install -r /opt/rif/requirements.txt
sudo -u rif /opt/rif/.venv/bin/playwright install --with-deps chromium
```

## 3. Local LLM

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen3.5:4b          # must match `model:` in config.yaml
systemctl status ollama         # start it before the first run
```

`config.yaml` uses `http://localhost:11434`. Groq is only a fallback and needs
`GROQ_API_KEY`; without it the pipeline continues without an LLM.

## 4. Git access for the server

The server must **pull** new code and **push** the run snapshot.

```bash
sudo -u rif ssh-keygen -t ed25519 -C "rif-server" -f /home/rif/.ssh/id_ed25519 -N ""
sudo -u rif cat /home/rif/.ssh/id_ed25519.pub
```

GitHub → repository → **Settings → Deploy keys → Add deploy key**, paste the key,
tick **Allow write access**. Then point the clone at SSH:

```bash
sudo -u rif git -C /opt/rif remote set-url origin git@github.com:Giresh-458/research-intelligence-framework.git
sudo -u rif git -C /opt/rif fetch origin
sudo -u rif ssh -T git@github.com      # expect a success message
```

`sudo -u rif git -C /opt/rif config user.email` / `user.name` must be set, or the
snapshot commit fails:

```bash
sudo -u rif git -C /opt/rif config user.email "rif@lab.local"
sudo -u rif git -C /opt/rif config user.name  "RIF lab server"
```

## 5. Configuration

```bash
sudo -u rif cp /opt/rif/deploy/env.example /opt/rif/.env
sudo -u rif nano /opt/rif/.env     # OPENALEX_API_KEY, optional GROQ_API_KEY
chmod 600 /opt/rif/.env
```

`RIF_GITHUB_TOKEN` is **not** needed on the server: it belongs to the hosted UI
(section 7). The server pushes with its deploy key.

## 6. Install the timers

```bash
sudo cp /opt/rif/deploy/systemd/rif-run.service /etc/systemd/system/
sudo cp /opt/rif/deploy/systemd/rif-run.timer   /etc/systemd/system/
sudo cp /opt/rif/deploy/systemd/rif-watch.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now rif-run.timer rif-watch.timer
```

- `rif-watch.timer` — every 10 minutes; it wakes the script, which does nothing
  unless the code changed **or** the open cycle's next stage-slice is due.
- `rif-run.timer` — daily at 03:00 as a backstop. The cycle layer closes the cycle
  only when every stage is finished and the seven days have elapsed; otherwise it
  is a no-op.

The script runs a slice when **either** is true:

1. **Code changed** since the last published run (a push). Commits that touch only
   `ui_snapshot/` are the server's own output and never trigger a run.
2. **A slice is due** for the open cycle — `RIF_SLICE_INTERVAL_HOURS`, default 4.
   Without this the seven-day cycle would stop after its first publish, because
   from then on every tick sees "only `ui_snapshot/` changed".

So a 10-minute tick does not mean a slice every 10 minutes: at the default, a
cycle takes about six slices a day, spread across its seven days.

Verify before enabling anything:

```bash
sudo -u rif .venv/bin/python run_cycle.py --status   # cycles, days and stages
sudo -u rif .venv/bin/python run_cycle.py --prune    # which cycles may be deleted
sudo -u rif RIF_DRY_RUN=1 bash /opt/rif/deploy/server_run.sh   # prints every step
sudo -u rif bash /opt/rif/deploy/server_run.sh                 # one real slice
systemctl list-timers 'rif-*'
journalctl -u rif-run.service -n 80 --no-pager
```

Useful knobs (environment, e.g. in `/opt/rif/.env` or the unit file):

| Variable | Meaning |
|---|---|
| `RIF_SLICE_INTERVAL_HOURS` | minimum hours between cycle slices (default 4) |
| `RIF_CYCLE_ARGS` | extra `run_cycle.py` arguments, e.g. `--collectors 4` |
| `RIF_SINGLE_RUN=1` | run the old single-shot `run_pipeline.py` once instead of a cycle |
| `RIF_FORCE=1` | run even when nothing changed |
| `RIF_DRY_RUN=1` | print every step, change nothing |

## 7. Hosted UI (Streamlit Community Cloud)

1. share.streamlit.io → New app → repo `Giresh-458/research-intelligence-framework`, branch
   `main`, main file `ui/streamlit_app.py`. The app installs
   `ui/requirements.txt` (slim: no torch/playwright) because it sits next to the
   app file.
2. Optional, **Settings → Secrets**, paste:

```toml
RIF_GITHUB_TOKEN  = "github_pat_..."   # fine-grained PAT, Contents: Read and write
RIF_SOURCES_REPO  = "Giresh-458/research-intelligence-framework"
RIF_SOURCES_BRANCH = "main"
```

   With this, sources added in the app are committed to `sources/`, so they
   survive redeploys and the server picks them up on its next pull. Without it the
   app still runs but says changes are local only.

3. **Settings → Sharing**: the repository and its `ui_snapshot/` are public, so the
   app can be public too. **But** with `RIF_GITHUB_TOKEN` set, the **Sources** and
   **Add source** pages let any visitor commit to `sources/`. Either leave the
   token out of a public app, or keep the app to invited viewers
   (“Only specific people can view this app”).

## 8. Operational notes

- The UI shows the newest run: the local `outputs/` folder if present, otherwise
  the committed `ui_snapshot/latest/`.
- Streamlit Community Cloud sleeps idle apps (roughly after 12h of no traffic) and
  waking takes 1-2 minutes. Each weekly snapshot push counts as activity; open the
  app once before a demo.
- Old runs are not deleted. Prune `outputs/pipeline_run/` when disk gets tight.
- Runtime grows with the raised crawl limits (24 pages / depth 3 per source,
  60 pages / depth 4 globally). Watch for HTTP 429s; lower the limits if a source
  rate-limits the server IP.
- `.env`, `.streamlit/secrets.toml` and `outputs/` are gitignored. Never commit them.
- Set the BIOS to restore power after an outage, and enable `ollama` plus the
  timers at boot, so an unattended server recovers by itself.
