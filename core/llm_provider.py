import urllib.error
import urllib.request
import json
import logging
from pathlib import Path
from typing import Any
import threading

import yaml
import time

LOGGER = logging.getLogger("rif.llm_provider")
CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"
DEFAULT_MODEL = "gemma"
DEFAULT_ENDPOINT = "http://localhost:11434/api/generate"
DEFAULT_TIMEOUT = 30
DEFAULT_RETRIES = 1
GROQ_DEFAULT_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
GROQ_DEFAULT_MODEL = "llama-3.3-70b-versatile"
GROQ_DEFAULT_TIMEOUT = 60


class LLMUnavailableError(RuntimeError):
    """No provider (local Ollama, then Groq) produced a response.

    Callers already treat an LLM failure as "continue without it"; this type keeps
    both provider errors in the message so the reason is visible in logs/reports.
    """

# Limit LLM concurrency to 2 simultaneous requests globally
_LLM_SEMAPHORE = threading.Semaphore(2)

def _configure_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        )

def _load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        LOGGER.warning("Config file %s not found. Using defaults.", CONFIG_PATH)
        return {}

    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
    except OSError as exc:
        LOGGER.warning("Could not read config file %s: %s", CONFIG_PATH, exc)
        return {}
    except yaml.YAMLError as exc:
        LOGGER.warning("Invalid YAML in %s: %s", CONFIG_PATH, exc)
        return {}

    if not isinstance(data, dict):
        LOGGER.warning("Expected %s to contain a key/value mapping. Using defaults.", CONFIG_PATH)
        return {}

    return data

def _settings() -> dict[str, Any]:
    config = _load_config()
    import os
    timeout = int(config.get("timeout", DEFAULT_TIMEOUT))
    if "RIF_LLM_TIMEOUT" in os.environ:
        timeout = max(1, int(os.environ["RIF_LLM_TIMEOUT"]))
    else:
        # A cold model load on a CPU busy with crawling took over 120 s (live
        # 2026-11-22: the only proposal candidate failed its alignment check on a
        # timeout); a warm request takes about 1 s.
        timeout = min(timeout, 300)
    # OLLAMA_HOST env var (set by docker-compose) overrides config/default
    ollama_host = os.environ.get("OLLAMA_HOST", "").strip()
    if ollama_host:
        endpoint = f"{ollama_host.rstrip('/')}/api/generate"
    else:
        endpoint = str(config.get("endpoint", DEFAULT_ENDPOINT))

    return {
        "model": str(config.get("model", DEFAULT_MODEL)),
        "endpoint": endpoint,
        "timeout": timeout,
        "retries": max(int(config.get("retries", DEFAULT_RETRIES)), 1),
    }

def _send_request(payload: dict[str, Any], endpoint: str, timeout: int) -> dict[str, Any]:
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with _LLM_SEMAPHORE:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")

    if not body.strip():
        raise RuntimeError("Ollama returned an empty response body.")

    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Ollama returned invalid JSON: {exc}") from exc

    return data

def build_generate_payload(prompt: str, selected_model: str) -> dict:
    """Ollama /api/generate payload with reproducible sampling by default.

    The pipeline uses the LLM for yes/no review decisions; default sampling
    changed the decision on identical evidence between runs (observed live).
    Ollama API docs, "Reproducible outputs": options {"seed": N, "temperature": 0}.
    Override with RIF_LLM_TEMPERATURE / RIF_LLM_SEED.
    """
    import os

    try:
        temperature = float(os.environ.get("RIF_LLM_TEMPERATURE", "0"))
    except ValueError:
        temperature = 0.0
    try:
        seed = int(os.environ.get("RIF_LLM_SEED", "42"))
    except ValueError:
        seed = 42
    return {
        "model": selected_model,
        "prompt": prompt.strip(),
        "stream": False,
        "options": {"temperature": temperature, "seed": seed},
        # Keep the model loaded between pipeline stages; Ollama's default unloads
        # it after 5 idle minutes and the reload is slow on CPU.
        "keep_alive": os.environ.get("RIF_LLM_KEEP_ALIVE", "30m"),
    }


def generate(prompt: str, model: str | None = None) -> str:
    """Generate text: local Ollama first, then Groq, then no LLM.

    Callers that need to keep running without an LLM already catch the failure
    (synthesis records ``available: false``; the proposal verifier fails closed).
    """
    _configure_logging()

    if not prompt or not prompt.strip():
        raise ValueError("Prompt must not be empty.")

    errors: list[str] = []
    try:
        text = _request_local(prompt, model)
        LOGGER.info("LLM provider: local Ollama")
        return text
    except Exception as exc:
        errors.append(f"local Ollama: {exc}")
        LOGGER.warning("Local LLM failed; trying Groq fallback: %s", exc)

    groq = _groq_settings()
    if groq is None:
        LOGGER.warning("No Groq fallback configured (set GROQ_API_KEY, or set RIF_LLM_DISABLE_GROQ=1 to silence).")
    else:
        try:
            text = _request_groq(prompt, groq)
            LOGGER.info("LLM provider: Groq (%s)", groq["model"])
            return text
        except Exception as exc:
            errors.append(f"Groq ({groq['model']}): {exc}")
            LOGGER.warning("Groq fallback failed: %s", exc)

    raise LLMUnavailableError("No LLM provider available — " + " | ".join(errors))


def _request_local(prompt: str, model: str | None = None) -> str:
    """Call the configured local Ollama endpoint (with its retry policy)."""
    settings = _settings()
    selected_model = model or settings["model"]
    payload = build_generate_payload(prompt, selected_model)
    # Qwen3 may otherwise spend the response budget on thinking tokens,
    # leaving the final response empty. Other model families keep their
    # existing request behavior.
    if selected_model.lower().startswith("qwen3"):
        payload["think"] = False

    last_error: Exception | None = None
    for attempt in range(1, settings["retries"] + 1):
        LOGGER.info(
            "Sending request to Ollama model '%s' at %s (attempt %s/%s)",
            selected_model,
            settings["endpoint"],
            attempt,
            settings["retries"],
        )
        try:
            result = _send_request(payload, settings["endpoint"], settings["timeout"])
            text = str(result.get("response", "")).strip()
            if not text:
                raise RuntimeError("Ollama response did not contain generated text.")
            return text
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace").strip()
            message = f"Ollama returned HTTP {exc.code}: {exc.reason}"
            if details:
                message = f"{message} | {details}"
            last_error = RuntimeError(message)
            LOGGER.error("HTTP error from Ollama: %s", last_error)
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            last_error = RuntimeError(f"Unable to connect to Ollama at {settings['endpoint']}: {reason}")
            LOGGER.error("Connection error from Ollama: %s", last_error)
        except TimeoutError:
            last_error = RuntimeError(f"Request to Ollama timed out after {settings['timeout']} seconds.")
            LOGGER.error("Timeout talking to Ollama: %s", last_error)
        except RuntimeError as exc:
            last_error = exc
            LOGGER.error("Invalid Ollama response: %s", exc)

        if attempt < settings["retries"]:
            LOGGER.info("Retrying in %s seconds...", 2 ** attempt)
            time.sleep(2 ** attempt)

    if last_error is None:
        raise RuntimeError("Generation failed for an unknown reason.")
    raise last_error


def _groq_settings() -> dict[str, Any] | None:
    """Groq fallback settings, or None when disabled/unconfigured.

    The API key is only read from the environment; it is never written to config.
    """
    import os

    disabled = os.environ.get("RIF_LLM_DISABLE_GROQ", "").strip().lower()
    if disabled in {"1", "true", "yes", "on"}:
        return None
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        return None

    config = _load_config().get("groq")
    if not isinstance(config, dict):
        config = {}
    if config.get("enabled") is False:
        return None

    endpoint = (
        os.environ.get("GROQ_BASE_URL", "").strip()
        or str(config.get("endpoint", GROQ_DEFAULT_ENDPOINT))
    ).rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"

    try:
        timeout = int(os.environ.get("GROQ_TIMEOUT", config.get("timeout", GROQ_DEFAULT_TIMEOUT)))
    except (TypeError, ValueError):
        timeout = GROQ_DEFAULT_TIMEOUT

    return {
        "api_key": api_key,
        "endpoint": endpoint,
        "model": os.environ.get("GROQ_MODEL", "").strip()
        or str(config.get("model", GROQ_DEFAULT_MODEL)),
        "timeout": max(timeout, 1),
        "max_tokens": int(config.get("max_tokens", 2048) or 2048),
    }


def _send_groq_request(payload: dict[str, Any], endpoint: str, api_key: str, timeout: int) -> dict[str, Any]:
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    with _LLM_SEMAPHORE:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")

    if not body.strip():
        raise RuntimeError("Groq returned an empty response body.")
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Groq returned invalid JSON: {exc}") from exc


def _request_groq(prompt: str, settings: dict[str, Any]) -> str:
    payload = {
        "model": settings["model"],
        "messages": [{"role": "user", "content": prompt.strip()}],
        "temperature": 0,
        "max_tokens": settings["max_tokens"],
    }
    result = _send_groq_request(payload, settings["endpoint"], settings["api_key"], settings["timeout"])
    try:
        text = str(result["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Groq response did not contain generated text: {exc}") from exc
    if not text:
        raise RuntimeError("Groq response did not contain generated text.")
    return text

def test_connection() -> str:
    """Run a simple connectivity test through the provider chain."""
    prompt = "Explain blockchain in one sentence"
    try:
        return generate(prompt)
    except Exception as exc:
        LOGGER.warning("LLM connectivity test failed: %s", exc)
        return f"Connection test failed: {exc}"

if __name__ == "__main__":
    print(test_connection())
