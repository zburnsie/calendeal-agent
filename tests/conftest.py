"""Shared test setup."""
import os
import tempfile

import pytest

# Tests never send LangSmith traces or call VirusTotal, even if a teammate's shell or .env sets them.
# Set before any test imports app code (load_dotenv doesn't override an existing variable).
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["VIRUSTOTAL_API_KEY"] = ""  # empty, not removed, so load_dotenv() in app code can't fill it in
# Own Chroma index per test run, so tests never share data/chroma with a running app or the e2e server.
os.environ["CALENDEAL_CHROMA_DIR"] = tempfile.mkdtemp(prefix="calendeal-chroma-")


@pytest.fixture(autouse=True)
def _private_link_cache(tmp_path, monkeypatch):
    """Each test gets its own empty VirusTotal cache instead of data/link_cache.json."""
    from calendeal import middleware

    monkeypatch.setattr(middleware, "CACHE", tmp_path / "link_cache.json")


# The browser tests (tests/e2e) need the dev extras. Without them, plain `pytest` still runs everything else.
try:
    import pytest_playwright  # noqa: F401
except ImportError:
    collect_ignore = ["e2e"]
