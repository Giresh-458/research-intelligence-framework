# Research Intelligence Framework (RIF)

**Live demo: https://rif-blockchain.streamlit.app** (an idle app can take a minute or two to wake up)

RIF is a multi-agent research intelligence pipeline for discovering and synthesizing blockchain research problems. Twelve collection agents gather signals for seven blockchain research areas (RWA, ESG, ZK-IoV, DID, DePIN, MEV, Stablecoins); the signals are processed through NLP clustering pipelines, and RIF drafts preliminary grant proposals aligned with active funding opportunities. The collection and processing steps run on a schedule without manual input, but the outputs are first-pass drafts for a human to review, not finished research or ready-to-submit proposals, and some automatic scans are less reliable than manual modes.

## Scope

- **Blockchain only.** A funding call is accepted only if its own text mentions blockchain, distributed ledgers or another blockchain technology (smart contracts, tokenisation, DeFi, zero-knowledge proofs, Federated Byzantine Agreement, ...). RIF's own tags and metadata never count. The rule lives in `core/blockchain_scope.py`; setting `RIF_PROJECT_SCOPE=all` disables it (used only by unit tests of unrelated selection rules).
- **Standing research programmes** are supported: a page that solicits proposals with yearless recurring deadlines ("The submission deadlines are March 31, June 30, ...") is treated as open until its next deadline, and when the funder lists topics instead of stating a problem, those topics are used verbatim as the call's research focus with **Low** confidence.
- **Honest limits.** Open blockchain *research* calls are rare at any moment; on 2026-11-22 the only one found was the Stellar Development Foundation's academic research grants. Developer and start-up grants are rejected because they are not research.

## Architecture

RIF uses a structured, sequential pipeline to move from raw web data to structured proposals:

1. **Context Initialization**: The orchestrator qualifies currently open funding calls, rejects non-research opportunities, and creates a strict `FundingCallContext` for each research-eligible call being processed.
2. **Context-Driven Collection**: 11 downstream agents run in a bounded parallel batch (using headless browsers and fallback engines), filtering all signals through the active funding context. Irrelevant signals are discarded.
3. **Data Normalization & Storage**: Extracted signals are preserved as provenance-rich intermediate Markdown artifacts, then normalized per funding call into structured JSON indexes and a SQLite evidence ledger.
4. **NLP Processing**:
   - **Tagging**: Normalizes research layers and domains.
   - **Clustering**: Groups conceptually identical problems via TF-IDF cosine similarity. (Note: LLM ambiguity resolution is supported but disabled for batch orchestrations to guarantee deterministic completion without API timeouts).
   - **Trends**: Identifies velocity and recurrence of themes.
5. **Baseline Intelligence**: Synthesizes processed evidence into structured artifacts with unbroken source provenance tracking.
6. **Proposal Generation**: Drafts preliminary grant proposals aligned with the funding context. **Safety gate:** The system refuses to generate proposals unless the idea passes its own checks (stated problem, research gap, testable hypothesis, measurable experiment, linked evidence), an external title-overlap search (OpenAlex) finds no close existing work, and the funding-alignment checks pass. The overlap search covers one database, so it screens for obvious prior work; it does not prove novelty.

## Core Components

- **12 Collection Agents**: Fetch and filter raw signals (Funding, Literature, Labs, Companies, Regulation, Open Source, Practitioners, Investment, Failure, Data Availability, Hackathons, Experts). They crawl fixed, curated source lists (`sources/*.yaml`); an additional adaptive research agent searches OpenAlex per selected call (per listed topic for open-topic programmes).
- **3 Processing Agents**: Normalize, group, and trend the data (Tagging, Clustering, Trends).
- **3 Intelligence Agents**: Generate insights and proposals (Ideas, Synthesis, Proposals).
- **Shared Orchestrator**: Located in `core/`, handles caching, LLM routing, and network boundaries.
- **Testing**: Over 1,600 deterministic Pytest regression tests validate evidence gates and limits.

## User interface

`streamlit run ui/streamlit_app.py` opens four pages:
- **Open calls**: two status tabs, **Open calls** and **Upcoming calls**, each with filters for **Only blockchain-related** (checkbox) and **Domain** (All domains or one of the 7). With the box checked you see one card per qualified call (the grant), and under it what the other agents found for that grant: per agent, only the items that passed the call's relevance gate, with quoted evidence and the recorded reason. Unchecking it also reveals **Domain calls — non-blockchain**: calls that match a domain but have no blockchain content (built by `core/domain_calls.py` from the run's funding artifacts), rendered in their own section, never counted as qualified and never carrying agent findings. The **Upcoming** tab lists announced calls whose opening date is still in the future (context only, no findings). Below the qualified cards, **Other blockchain calls — not qualified** lists the open blockchain calls that failed the research, eligibility or verifiability gates, each with its recorded reason. Agents with nothing related are summarised in a single line; the full "checked and not used" audit trail stays in a collapsed expander. Funding-source URLs are managed on the **Sources** and **Add source** pages. Everything shown is read from the run folder.
- **Pipeline**: the live workflow for the current run — Funding → Call gate → the 11 collector agents → Relevance gate → Synthesis → Ideas → Proposals. Done nodes are green with elapsed time, the running node is blue, pending is grey, failures are red with the recorded reason, and skipped branches are dashed. If no call passes the gate the flow stops at the gate. Progress comes from `workflow/pipeline_progress.json`, written by the running pipeline.
- **Sources**: every agent's URLs; edit (after a live reachability/robots.txt/duplicate check) or delete any of them.
- **Add source**: add a URL or organisation name to an agent, with page checks and agent suggestions.

Runs are started from the host with `python run_pipeline.py`.

## Invocation

The canonical orchestrator is `run_pipeline.py`. The historical `run_full_pipeline.py` command remains supported as a compatibility entry point and delegates to the same implementation.

```bash
python run_pipeline.py
# Compatibility alias for existing deployment scripts:
python run_full_pipeline.py
```

Batch-2 can also be executed independently from a previously saved Batch-1 context, without rerunning funding discovery:

```powershell
python scripts/pipeline_tools/run_batch2.py --funding-context-file "outputs/pipeline_run/<run_id>/workflow/funding_contexts.json" --profile refresh
```

Use `--dry-run` to inspect the planned 11-collector batch without fetching or normalizing evidence. See [Batch-2 collection and normalization](docs/BATCH2_COLLECTION_NORMALIZATION.md) for Windows setup, outputs, provenance rules, and runtime dependencies.

The canonical runner provides:
- Live source refresh by default (use `--scheduled-refresh` to opt into configured refresh schedules)
- Run-scoped artifacts under `outputs/pipeline_run/<run_id>/` to prevent cross-run evidence mixing; `workflow/pipeline_summary.json` lists every call rejected at selection with its reasons (`rejected_at_selection`)
- Per-run source-check state kept out of git in `outputs/workflow/source_registry_state.json`; the tracked `sources/source_registry.json` holds only the curated source list
- A downstream collection-health gate and stage-level quality checks
- Per-call reports and provenance, with proposal generation blocked when required evidence or upstream stages fail
- SQLite persistence for source and evidence memory
- Centralized LLM routing via `core/llm_provider.py`: local Ollama first, Groq only when the local call fails and `GROQ_API_KEY` is set, otherwise the stage continues without an LLM

## Getting started

Python 3.11 or newer.

```bash
git clone https://github.com/Giresh-458/research-intelligence-framework.git
cd research-intelligence-framework
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
cp deploy/env.example .env                          # add OPENALEX_API_KEY, optional GROQ_API_KEY

python run_cycle.py              # advance the current cycle by one stage
streamlit run ui/streamlit_app.py
python -m pytest -q              # the regression suite
```

A local [Ollama](https://ollama.com) with the `model:` from `config.yaml` is used for the LLM steps; without it the pipeline falls back to Groq or runs without an LLM.

## Deployment

- **Pipeline**: GitHub Actions (`.github/workflows/rif-cycle.yml`) runs one full cycle daily and commits the result to `ui_snapshot/`.
- **UI**: Streamlit Community Cloud serves `ui/streamlit_app.py` from `main` and shows the committed snapshot.
- A lab GPU server with systemd timers is still supported as an alternative.

See [deploy/README.md](deploy/README.md) and [docs/CI_CD_PIPELINE.md](docs/CI_CD_PIPELINE.md).

## Project layout

```text
agents/        collection, processing and intelligence agents
core/          orchestration, cycle runner, gates, crawling, LLM routing, storage
sources/       curated source lists per agent (YAML) and the source registry
ui/            Streamlit app (with its own slim requirements.txt for hosting)
ui_snapshot/   published pipeline results the hosted UI reads (written by the pipeline)
deploy/        cloud runner, lab-server scripts, systemd units, nginx config
scripts/       maintenance and batch tools
tests/         Pytest regression suite
evaluation/    golden cases and fixtures
docs/          architecture and stage documentation (docs/history: past remediation logs)
run_cycle.py   advance the multi-day cycle by one stage-slice
run_pipeline.py  run the whole pipeline once
```

## License

[MIT](LICENSE)
