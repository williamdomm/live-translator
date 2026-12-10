import os

import pytest

# Tests read English UI text whatever the developer saved as their own preference.
os.environ["LIVETRANS_UI_LANGUAGE"] = "en"


@pytest.fixture(autouse=True)
def _own_preferences(tmp_path_factory, monkeypatch):
    """Each test starts from default preferences and never writes the developer's real settings, measured
    speeds or logs."""
    from livetrans.config import settings

    home = tmp_path_factory.mktemp("livetrans")
    monkeypatch.setattr(settings, "prefs_file", lambda: home / "settings.json")
    monkeypatch.setenv("LIVETRANS_MODELS_DIR", str(home / "models"))  # speeds, logs: never the real ones
    settings.get_settings.cache_clear()
    yield
    settings.get_settings.cache_clear()
