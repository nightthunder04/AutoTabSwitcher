"""Settings validation and persistence across restarts."""

from __future__ import annotations

import json

from app.core.browsers import SUPPORTED_BROWSERS
from app.config.settings_store import (
    MAX_DURATION_SECONDS,
    MIN_DURATION_SECONDS,
    AppSettings,
    SettingsStore,
)
from app.core.paths import default_settings_file, user_settings_file


def test_shipped_defaults_match_specification():
    defaults = SettingsStore(user_settings_file(), default_settings_file()).load_defaults()
    assert defaults.idle_threshold_seconds == 30 * 60
    assert defaults.switch_interval_seconds == 5 * 60
    assert defaults.browser_selection == "all"


def test_settings_persist_after_restart(tmp_path):
    path = tmp_path / "settings.json"
    custom = AppSettings(
        idle_threshold_seconds=45,
        switch_interval_seconds=20,
        browser_selection="edge",
        tab_scope="current_window",
        start_with_windows=True,
        minimize_to_tray=False,
        start_monitoring_on_launch=True,
        theme="dark",
    )
    SettingsStore(path).save(custom)
    reloaded = SettingsStore(path).load()  # a fresh store simulates an app restart
    assert reloaded == custom


def test_missing_file_gives_defaults(tmp_path):
    assert SettingsStore(tmp_path / "nope.json").load() == AppSettings()


def test_corrupt_file_is_quarantined_and_defaults_used(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings()
    assert not path.exists()
    assert (tmp_path / "settings.json.corrupt").exists()


def test_invalid_values_are_clamped_and_unknown_keys_ignored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "idle_threshold_seconds": 1,
                "switch_interval_seconds": 10**9,
                "browser_selection": "netscape",
                "theme": "neon",
                "unexpected": 42,
            }
        ),
        encoding="utf-8",
    )
    settings = SettingsStore(path).load()
    assert settings.idle_threshold_seconds == MIN_DURATION_SECONDS
    assert settings.switch_interval_seconds == MAX_DURATION_SECONDS
    assert settings.browser_selection == "all"
    assert settings.theme == "system"


def test_partial_file_keeps_defaults_for_missing_keys(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"switch_interval_seconds": 60}), encoding="utf-8")
    settings = SettingsStore(path).load()
    assert settings.switch_interval_seconds == 60
    assert settings.idle_threshold_seconds == AppSettings().idle_threshold_seconds


def test_save_is_atomic_and_leaves_no_temp_file(tmp_path):
    path = tmp_path / "nested" / "settings.json"
    SettingsStore(path).save(AppSettings())
    assert path.exists()
    assert list(path.parent.iterdir()) == [path]


def test_selected_browsers():
    assert AppSettings(browser_selection="all").selected_browsers() == SUPPORTED_BROWSERS
    assert AppSettings(browser_selection="firefox").selected_browsers() == ("firefox",)
    assert AppSettings(browser_selection="edge").selected_browsers() == ("edge",)


def test_legacy_both_selection_migrates_to_all(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"browser_selection": "both"}), encoding="utf-8")
    assert SettingsStore(path).load().browser_selection == "all"
