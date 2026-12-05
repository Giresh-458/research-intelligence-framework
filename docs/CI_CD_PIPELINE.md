# CI/CD

Everything runs on GitHub Actions. There is one branch, `main`.

## Continuous integration

Three workflows run on every push and pull request to `main`. Pushes that only
change `ui_snapshot/` (pipeline output) are skipped.

| Workflow | File | What it checks |
|---|---|---|
| RIF funding and collection quality gates | `eu-funding-tests.yml` | the full Pytest suite (about 1,350 tests), then the funding, EU query-budget and collection-quality groups on their own |
| RIF 11-collector contract checks | `collection-agent-contract-tests.yml` | every collection agent's contract, crawler limits, robots.txt and redirect policy |
| RIF normalization and provenance regression tests | `normalization-provenance-tests.yml` | normalization, evidence ledger and provenance rules |

The tests are deterministic: they use fixtures and mocks, never the live web or an
LLM, so they run on a standard CPU runner. Pull requests run the funding workflow
only when the files it covers change.

## Continuous deployment

**Pipeline.** `rif-cycle.yml` runs the pipeline itself: daily at 02:17 UTC, or on
demand from **Actions → RIF cycle (cloud) → Run workflow**. It runs one full cycle
(funding → collect → downstream → report) with Ollama on the runner's CPU, then
commits the result to `ui_snapshot/` on `main`. Details:
[deploy/README.md](../deploy/README.md#cloud-mode-github-actions-no-lab-server).

**UI.** Streamlit Community Cloud serves `ui/streamlit_app.py` from `main` and
redeploys on every push, so each new snapshot appears in the app without any
manual step.

```
push to main ──► CI tests
daily 02:17 UTC ──► rif-cycle: run a cycle ──► commit ui_snapshot/ ──► Streamlit app updates
```

## Secrets

| Secret | Used by | Required |
|---|---|---|
| `OPENALEX_API_KEY` | `rif-cycle.yml` (10x OpenAlex rate budget) | recommended |
| `GROQ_API_KEY` | `rif-cycle.yml` (LLM fallback when Ollama fails) | optional |
| `RIF_GITHUB_TOKEN` | Streamlit app secrets (commit sources added in the UI) | optional |
