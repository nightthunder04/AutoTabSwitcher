"""Native host manifest/registry logic, using an in-memory fake of winreg."""

from __future__ import annotations

import base64
import hashlib
import json

from app.browser.host_registration import (
    BROWSER_REGISTRY_PATHS,
    HOST_DESCRIPTION,
    NativeHostRegistrar,
    build_dev_launcher,
    build_firefox_host_manifest,
    build_host_manifest,
    gecko_id_from_manifest,
    extension_id_from_manifest,
    extension_id_from_public_key,
)
from app.core.paths import NATIVE_HOST_NAME, extension_dir

EXPECTED_EXTENSION_ID = "cknmhofndjicmjfdpehhljocapahkgkp"
EXPECTED_GECKO_ID = "workspace-assistant@autotabswitcher.local"


class FakeKey:
    def __init__(self, store, path):
        self.store, self.path = store, path

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1
    KEY_SET_VALUE = 2

    def __init__(self):
        self.values: dict[tuple[str, str], str] = {}

    def CreateKey(self, root, path):  # noqa: N802 (mirrors winreg)
        return FakeKey(self, path)

    def OpenKey(self, root, path, *args):  # noqa: N802
        if not any(key[0] == path for key in self.values):
            raise FileNotFoundError(path)
        return FakeKey(self, path)

    def SetValueEx(self, key, name, reserved, kind, value):  # noqa: N802
        self.values[(key.path, name)] = value

    def QueryValueEx(self, key, name):  # noqa: N802
        try:
            return self.values[(key.path, name)], self.REG_SZ
        except KeyError:
            raise FileNotFoundError(name) from None

    def DeleteKey(self, root, path):  # noqa: N802
        keys = [key for key in self.values if key[0] == path]
        if not keys:
            raise FileNotFoundError(path)
        for key in keys:
            del self.values[key]


def test_extension_id_algorithm_matches_chromium():
    key = base64.b64encode(b"example public key").decode()
    digest = hashlib.sha256(b"example public key").hexdigest()[:32]
    expected = "".join("abcdefghijklmnop"[int(c, 16)] for c in digest)
    assert extension_id_from_public_key(key) == expected


def test_bundled_extension_has_stable_id():
    assert extension_id_from_manifest(extension_dir() / "manifest.json") == EXPECTED_EXTENSION_ID


def test_host_manifest_contents(tmp_path):
    manifest = build_host_manifest(tmp_path / "host.bat", ["abc"])
    assert manifest == {
        "name": NATIVE_HOST_NAME,
        "description": HOST_DESCRIPTION,
        "path": str(tmp_path / "host.bat"),
        "type": "stdio",
        "allowed_origins": ["chrome-extension://abc/"],
    }


def test_firefox_host_manifest_lists_addon_ids(tmp_path):
    manifest = build_firefox_host_manifest(tmp_path / "host.bat", [EXPECTED_GECKO_ID])
    assert manifest["allowed_extensions"] == [EXPECTED_GECKO_ID]
    assert "allowed_origins" not in manifest
    assert manifest["name"] == NATIVE_HOST_NAME


def test_bundled_extension_declares_gecko_id():
    assert gecko_id_from_manifest(extension_dir() / "manifest.json") == EXPECTED_GECKO_ID


def test_every_browser_family_is_registered():
    assert set(BROWSER_REGISTRY_PATHS) == {"chrome", "edge", "brave", "chromium", "firefox"}
    assert all(path.endswith(NATIVE_HOST_NAME) for path in BROWSER_REGISTRY_PATHS.values())


def test_dev_launcher_never_echoes_to_stdout(tmp_path):
    script = build_dev_launcher(tmp_path / "python.exe", tmp_path)
    assert script.startswith("@echo off\r\n")
    assert "-m app.browser.native_host" in script


def test_register_status_and_unregister(tmp_path):
    registry = FakeWinreg()
    registrar = NativeHostRegistrar(manifest_dir=tmp_path, registry=registry)
    assert registrar.needs_registration()

    statuses = registrar.register()
    assert all(status.registered for status in statuses)
    assert not registrar.needs_registration()
    for target, path in BROWSER_REGISTRY_PATHS.items():
        expected = registrar.firefox_manifest_path if target == "firefox" else registrar.manifest_path
        assert registry.values[(path, "")] == str(expected)

    manifest = json.loads(registrar.manifest_path.read_text(encoding="utf-8"))
    assert manifest["allowed_origins"] == [f"chrome-extension://{EXPECTED_EXTENSION_ID}/"]
    firefox_manifest = json.loads(registrar.firefox_manifest_path.read_text(encoding="utf-8"))
    assert firefox_manifest["allowed_extensions"] == [EXPECTED_GECKO_ID]
    assert firefox_manifest["path"] == manifest["path"]
    assert (tmp_path / "autotabswitcher_host.bat").exists()

    registrar.unregister()
    assert registrar.needs_registration()


def test_stale_registration_is_detected(tmp_path):
    registry = FakeWinreg()
    registrar = NativeHostRegistrar(manifest_dir=tmp_path, registry=registry)
    registrar.register()
    manifest = json.loads(registrar.manifest_path.read_text(encoding="utf-8"))
    manifest["path"] = str(tmp_path / "old_install" / "host.exe")
    registrar.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    statuses = {status.browser: status for status in registrar.status()}
    assert not statuses["chrome"].registered
    assert statuses["chrome"].detail == "Registered for a different install"
