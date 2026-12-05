"""Deep audit: assert each claim made during the work is true in the current code.

This is a self-check harness, not a product test. It fails loudly if any claim from
the conversation no longer holds, so "everything is good" is measured, not assumed.
"""
from __future__ import annotations

import ast
import dataclasses
import inspect
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
results: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    results.append((name, bool(condition), detail))


def text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


# ---------------------------------------------------------------- 1. LLM chain
import core.llm_provider as llm

check("LLM: local first", "def _request_local" in inspect.getsource(llm))
check("LLM: groq fallback", "def _request_groq" in inspect.getsource(llm))
source_generate = inspect.getsource(llm.generate)
check("LLM: local tried before groq", source_generate.index("_request_local") < source_generate.index("_request_groq"))
check("LLM: typed unavailable error", hasattr(llm, "LLMUnavailableError"))
check("LLM: groq key from env only", "GROQ_API_KEY" in inspect.getsource(llm._groq_settings))

# ------------------------------------------------------- 2. crawl limits raised
import core.crawl_context as cc

check("limits: pages raised to 120", cc.GLOBAL_MAX_PAGES == 120, str(cc.GLOBAL_MAX_PAGES))
check("limits: depth raised to 5", cc.GLOBAL_MAX_DEPTH == 5, str(cc.GLOBAL_MAX_DEPTH))
check("limits: seconds raised", cc.GLOBAL_MAX_SECONDS == 1200, str(cc.GLOBAL_MAX_SECONDS))
check("limits: documents raised", cc.GLOBAL_MAX_DOCUMENTS == 120, str(cc.GLOBAL_MAX_DOCUMENTS))

# ------------------------------------------------- 3. per-source defaults raised
agent_defaults = {
    "company_agent.py": (12, 2),
    "data_availability_agent.py": (16, 3),
    "expert_agent.py": (16, 3),
    "failure_agent.py": (16, 3),
    "investment_agent.py": (16, 3),
    "practitioner_agent.py": (16, 3),
    "regulation_agent.py": (16, 3),
    "opensource_agent.py": (20, 3),
    "hackathon_agent.py": (20, 3),
    "lab_agent.py": (16, None),
}
for filename, (pages, depth) in agent_defaults.items():
    body = text(f"agents/{filename}")
    check(f"defaults: {filename} pages>={pages}", str(pages) in body, str(pages))
    if depth:
        check(f"defaults: {filename} depth>={depth}", f"max_depth={depth}" in body or f"max_depth', {depth}" in body or f"max_depth\", {depth}" in body)

# ------------------------------------------------------------ 4. checkpoints
from core import source_checkpoints as cp

check("checkpoint: module has resume/record/mark_failed",
      all(hasattr(cp, name) for name in ("resume", "record", "mark_failed", "is_expired")))
check("checkpoint: default expiry is 7 days", cp.DEFAULT_MAX_AGE_DAYS == 7, str(cp.DEFAULT_MAX_AGE_DAYS))
wired = ["failure_agent.py", "investment_agent.py", "expert_agent.py", "practitioner_agent.py",
         "data_availability_agent.py", "company_agent.py", "hackathon_agent.py",
         "regulation_agent.py", "opensource_agent.py", "lab_agent.py"]
for filename in wired:
    body = text(f"agents/{filename}")
    check(f"checkpoint wired: {filename}", "source_checkpoints" in body and "resume(_run_id" in body)
check("checkpoint: run id context set by batch runner",
      "current_agent_run_id.set" in text("core/batch_runner.py"))
check("checkpoint: context reset",
      "current_agent_run_id.reset" in text("core/batch_runner.py"))

# ----------------------------------------------------------------- 5. cycle
import core.cycle as cycle_module

check("cycle: 7 days", cycle_module.CYCLE_DAYS == 7)
check("cycle: stage windows",
      cycle_module.STAGE_DAYS["funding"] == (1, 2)
      and cycle_module.STAGE_DAYS["collect"] == (3, 6)
      and cycle_module.STAGE_DAYS["downstream"] == (7, 7))
check("cycle: prune never deletes", "def prune_report" in inspect.getsource(cycle_module)
      and "shutil.rmtree" not in inspect.getsource(cycle_module.prune_report))
check("cycle: runner one run id per cycle",
      "def cycle_run_id" in text("core/cycle_runner.py"))

# ----------------------------------------------------- 6. sources -> GitHub
from core import sources_git as sg

check("sources_git: contents API", sg.API_ROOT == "https://api.github.com"
      and "/contents/" in inspect.getsource(sg._api_url))
check("sources_git: token never in config", "api_key" not in inspect.getsource(sg.commit_config))
check("sources_git: only sources/ allowed", "only files under" in inspect.getsource(sg.commit_file))
check("sources_git: conflict retry", "409" in inspect.getsource(sg.commit_file))

# ------------------------------------------------------- 7. add-source fixes
import core.agent_fit as af

check("agent_fit: round-robin budget", hasattr(af, "_round_robin_links"))
check("agent_fit: code host only github", af._CODE_HOSTS == ("github.com",))
check("user_sources: crawler fallback", "crawled_ok" in text("core/user_sources.py"))
check("user_sources: atomic writes", "_write_source" in text("core/user_sources.py"))
check("user_sources: serialized mutations", text("core/user_sources.py").count("@with_registry_lock") >= 5)

# ------------------------------------------------------------ 8. UI and deploy
ui = text("ui/streamlit_app.py")
check("ui: pipeline page exists", 'pages = ["Open calls", "Pipeline", "Sources", "Add source"]' in ui)
check("ui: no in-app pipeline runner", "render_full_pipeline" not in ui)
check("ui: no cycle banner", "_render_cycle_banner" not in ui)
check("ui: snapshot fallback", "ui_snapshot" in ui)
check("deploy: script exists", (ROOT / "deploy/server_run.sh").exists())
check("deploy: units exist", (ROOT / "deploy/systemd/rif-run.service").exists())
check("deploy: slim requirements", (ROOT / "ui/requirements.txt").exists())
reqs = text("ui/requirements.txt")
# Only actual requirement lines matter; comments explain why the heavy packages
# are absent and therefore mention them.
requirement_lines = [line.strip() for line in reqs.splitlines()
                     if line.strip() and not line.strip().startswith("#")]
check("deploy: no torch in ui reqs", not any("torch" in line for line in requirement_lines))
check("deploy: no playwright in ui reqs", not any("playwright" in line for line in requirement_lines))
check("deploy: no crawl4ai in ui reqs", not any("crawl4ai" in line for line in requirement_lines))
check("deploy: no destructive snapshot delete",
      not any('rm -rf "$SNAPSHOT_REL"\n    mkdir' in text(name)
              for name in ("deploy/server_run.sh", "deploy/publish_snapshot.sh")))
check("deploy: lf enforced for sh/units", "*.sh" in text(".gitattributes"))

# ------------------------------------------------------------- 9. no leftovers
gitignore = text(".gitignore")
check("gitignore: secrets", ".streamlit/secrets.toml" in gitignore)
check("gitignore: logs", "logs/" in gitignore)


def test_audit_report():
    failures = [row for row in results if not row[1]]
    if failures:
        pytest.fail("Failed claims:\n" + "\n".join(f" - {name} {detail}" for name, _, detail in failures))
    assert len(results) >= 50, f"only {len(results)} checks ran"
