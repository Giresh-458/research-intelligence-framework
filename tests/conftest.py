import pytest
import core.llm_provider as llm_provider

@pytest.fixture(autouse=True)
def mock_llm_provider(monkeypatch):
    def fake_generate(prompt: str, model: str | None = None) -> str:
        return '{"same_cluster": false, "confidence": 0.5, "reason": "mocked", "supported": true, "aligned": true}'
    monkeypatch.setattr(llm_provider, "generate", fake_generate)


@pytest.fixture
def mocked_batch3_outputs(monkeypatch):
    """For orchestration tests whose mocked run_stage writes no processing files.

    The real Batch-3 output contract is exercised in tests/test_batch3_contract.py;
    tests that mock tagging/clustering/trend opt into this fixture explicitly.
    """
    import core.batch3 as batch3

    monkeypatch.setattr(batch3, "validate_batch3_outputs", lambda call_root, funding_call_id: [])


@pytest.fixture(autouse=True)
def _isolate_source_registry_writes(monkeypatch, tmp_path):
    """Tests must never rewrite the tracked sources/source_registry.json.

    Batch-2 registry preparation and agent runs call sync_source_registry() with its
    default path (the real file); found by running the suite with the file read-only
    (tests/test_adaptive_area_filtering.py, tests/test_batch2_runner.py). Redirect the
    default to a per-test copy; an explicit registry_path is still honoured.
    """
    import shutil
    import core.agent_registry as agent_registry
    import core.batch2 as batch2
    import core.source_registry as source_registry

    original = source_registry.sync_source_registry
    temp_registry = tmp_path / "_isolated_registry" / "source_registry.json"
    temp_registry.parent.mkdir(parents=True, exist_ok=True)
    if source_registry.SOURCE_REGISTRY_PATH.exists():
        shutil.copyfile(source_registry.SOURCE_REGISTRY_PATH, temp_registry)

    def isolated_sync(*args, **kwargs):
        kwargs.setdefault("registry_path", temp_registry)
        return original(*args, **kwargs)

    for module in (source_registry, batch2, agent_registry):
        monkeypatch.setattr(module, "sync_source_registry", isolated_sync)
    yield


@pytest.fixture(autouse=True)
def _isolate_ui_snapshot_writes(monkeypatch):
    """Tests must never rewrite the tracked ui_snapshot/ tree.

    run_pipeline.main() and the cycle runner hand ProgressWriter the tracked
    ui_snapshot/latest/workflow directory, and ProgressWriter mirrors every progress
    write into it when it exists, so any test that runs the pipeline overwrote the
    committed pipeline_progress.json. Drop only snapshot dirs inside the real
    ui_snapshot/; tests that pass their own tmp snapshot_dir are unaffected.
    """
    from pathlib import Path

    import core.pipeline_progress as pipeline_progress

    tracked = (Path(__file__).resolve().parent.parent / "ui_snapshot").resolve()
    original_init = pipeline_progress.ProgressWriter.__init__

    def isolated_init(self, *args, **kwargs):
        snapshot_dir = kwargs.get("snapshot_dir")
        if snapshot_dir is not None and Path(snapshot_dir).resolve().is_relative_to(tracked):
            kwargs["snapshot_dir"] = None
        return original_init(self, *args, **kwargs)

    monkeypatch.setattr(pipeline_progress.ProgressWriter, "__init__", isolated_init)


@pytest.fixture(autouse=True, scope="session")
def _tracked_registry_unchanged_guard():
    """Fail the run if any test still modifies the tracked registry file."""
    from core.source_registry import SOURCE_REGISTRY_PATH

    before = SOURCE_REGISTRY_PATH.read_bytes() if SOURCE_REGISTRY_PATH.exists() else None
    yield
    after = SOURCE_REGISTRY_PATH.read_bytes() if SOURCE_REGISTRY_PATH.exists() else None
    if before is not None and after != before:
        SOURCE_REGISTRY_PATH.write_bytes(before)  # restore, then fail loudly
        pytest.fail("A test modified the tracked sources/source_registry.json (restored).", pytrace=False)


@pytest.fixture(autouse=True)
def _lexical_mission_gate_in_unit_tests(monkeypatch):
    """Unit tests run the mission gate lexical-only (deterministic, no model load).

    Production defaults the semantic pass on (core.mission_gate); tests that cover
    the semantic tier set RIF_SEMANTIC_GATE explicitly.
    """
    monkeypatch.setenv("RIF_SEMANTIC_GATE", "false")


@pytest.fixture(autouse=True)
def _no_openalex_disk_cache_in_unit_tests(monkeypatch):
    """Unit tests never read or write the OpenAlex response cache."""
    import core.http_client as http_client

    monkeypatch.setenv("RIF_OPENALEX_CACHE_DIR", "")
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.setattr(http_client, "_OPENALEX_EXHAUSTED_UNTIL", 0.0)


@pytest.fixture(autouse=True)
def _project_scope_off_for_unrelated_selection_tests(monkeypatch):
    """Selection tests use generic sample calls ("Call A"). The blockchain-only
    project scope (production default) is exercised by tests/test_blockchain_scope.py,
    which sets RIF_PROJECT_SCOPE=blockchain explicitly."""
    monkeypatch.setenv("RIF_PROJECT_SCOPE", "all")


@pytest.fixture(autouse=True)
def _no_live_llm_in_unit_tests(monkeypatch):
    """Unit tests must not reach a local Ollama server: CI has none, so a test that
    silently used it locally failed only in CI (test_provenance_trace, 2026-11-22).
    Tests that need an LLM answer patch core.llm_provider.generate explicitly."""
    import core.llm_provider as llm_provider

    def _blocked(*args, **kwargs):
        raise RuntimeError("live LLM calls are disabled in unit tests")

    monkeypatch.setattr(llm_provider, "_send_request", _blocked)
    monkeypatch.setattr(llm_provider, "_send_groq_request", _blocked)
