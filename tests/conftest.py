import os

import pytest

# Tests read English UI text whatever the developer saved as their own preference.
os.environ["LIVETRANS_UI_LANGUAGE"] = "en"


@pytest.fixture(autouse=True)
def _own_preferences(tmp_path_factory, monkeypatch):
    """Each test starts from default preferences and never writes the developer's real settings file."""
    from livetrans.config import settings

    prefs = tmp_path_factory.mktemp("prefs") / "settings.json"
    monkeypatch.setattr(settings, "prefs_file", lambda: prefs)
    settings.get_settings.cache_clear()
    yield
    settings.get_settings.cache_clear()
