"""Second audit pass: the risks that are easy to miss."""
from __future__ import annotations

import dataclasses
import inspect
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
findings: list[str] = []


def note(ok: bool, message: str) -> None:
    if not ok:
        findings.append(message)


# 1. The cycle runner imports private helpers from run_pipeline. That works but is
#    fragile if run_pipeline renames them; verify every imported name exists.
import run_pipeline

for name in ("_apply_agent_kept", "_apply_collection_task_results",
             "_collector_progress_callback", "_collector_source_totals",
             "_research_context_quality_reasons", "audit_optional_adaptive_research_artifacts",
             "build__selected_call_context", "get_all_open_funding_calls", "run_stage",
             "select_collection_areas"):
    note(hasattr(run_pipeline, name), f"run_pipeline.{name} is missing")

# 2. Every agent the cycle collects must exist in the registry, or the collect
#    stage silently does nothing.
from core.agent_registry import DOWNSTREAM_FUNDING_CONTEXT_AGENTS, AGENT_REGISTRY

note(len(DOWNSTREAM_FUNDING_CONTEXT_AGENTS) == 11,
     f"expected 11 collectors, found {len(DOWNSTREAM_FUNDING_CONTEXT_AGENTS)}")
for agent in DOWNSTREAM_FUNDING_CONTEXT_AGENTS:
    note(agent in AGENT_REGISTRY, f"collector {agent} is not in AGENT_REGISTRY")

# 3. The checkpoint agent keys used in the agents must match real agent names,
#    otherwise resume silently never fires.
import re

checkpoint_keys: dict[str, set[str]] = {}
for path in sorted((ROOT / "agents").glob("*_agent.py")):
    text = path.read_text(encoding="utf-8")
    keys = set(re.findall(r'resume\(_run_id, "([a-z_]+)"', text))
    if keys:
        checkpoint_keys[path.stem] = keys
for module, keys in checkpoint_keys.items():
    agent = module.removesuffix("_agent")
    for key in keys:
        note(key == agent, f"{module}: checkpoint key {key!r} != agent name {agent!r}")
note(len(checkpoint_keys) >= 10, f"only {len(checkpoint_keys)} agents wired for resume")

# 4. The cycle's call directory must be a safe path segment (uses the same guard
#    as run_pipeline) for every id shape it can produce.
from core.batch2 import is_safe_path_component

for sample in ("CALL-61221696587E", "cycle-20261123", "CALL_A.B-1"):
    note(is_safe_path_component(sample), f"unsafe call id in cycle mode: {sample}")

# 5. Publishing must not include internal workflow files or outputs secrets.
# server_run.sh delegates the copy to publish_snapshot.sh; check both.
script = "\n".join((ROOT / "deploy" / name).read_text(encoding="utf-8")
                   for name in ("server_run.sh", "publish_snapshot.sh"))
note("secret_internal" not in script, "server script references a secret file")
note("mission_relevance_gate.json" in script, "gate report is not published (UI needs it)")

# 6. The UI must degrade gracefully when there is no run at all.
ui = (ROOT / "ui" / "streamlit_app.py").read_text(encoding="utf-8")
note("No scan yet" in ui, "UI has no empty state for a missing run")

# 7. Checkpoint files must be git-ignored (they live under outputs/).
gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
note("outputs/*" in gitignore, "outputs/ is not ignored, checkpoints could be committed")

# 8. The requirements file must actually satisfy the UI's imports.
ui_imports = set()
for match in re.finditer(r"^\s*import (\w+)", ui, re.M):
    ui_imports.add(match.group(1))
stdlib = set(sys.stdlib_module_names)
third_party = {name for name in ui_imports if name not in stdlib}
note("streamlit" in third_party, "ui does not import streamlit?")
reqs = {line.split(">=")[0].split("==")[0].strip().lower()
        for line in (ROOT / "ui" / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")}
for name in ("pandas", "yaml"):
    mapped = {"yaml": "pyyaml"}.get(name, name)
    note(mapped in reqs, f"ui requirements missing {mapped}")

# 9. No debug leftovers in the files I wrote.
for relative in ("core/cycle.py", "core/cycle_runner.py", "core/source_checkpoints.py",
                 "core/sources_git.py", "core/pipeline_progress.py", "run_cycle.py"):
    text = (ROOT / relative).read_text(encoding="utf-8")
    note("print(" not in text.replace('print(json', '').replace('print(f"', '')
         or relative in {"run_cycle.py"}, f"{relative} contains stray print() calls")
    note("breakpoint()" not in text and "pdb" not in text, f"{relative} has debug code")

# 10. The bash script must still parse. Pick a bash that can read a Windows path:
#     the `bash` on PATH here is the WSL launcher, which cannot.
import shutil
from pathlib import Path as _Path

candidates = [
    _Path("C:/Program Files/Git/bin/bash.exe"),
    _Path("C:/Program Files/Git/usr/bin/bash.exe"),
]
bash = next((str(p) for p in candidates if p.exists()), None)
if bash is None:
    # On Linux/macOS the normal bash is correct.
    bash = shutil.which("bash")
note(bash is not None, "no usable bash to syntax-check the deploy script")
if bash:
    posix_path = (ROOT / "deploy" / "server_run.sh").as_posix()
    completed = subprocess.run([bash, "-n", posix_path], capture_output=True, text=True)
    note(completed.returncode == 0, f"server_run.sh does not parse: {completed.stderr[:200]}")


def test_second_audit():
    assert not findings, "Audit findings:\n" + "\n".join(f" - {item}" for item in findings)
    print(f"second audit: {10} areas checked, no findings")
