"""Registers the native messaging host with Chrome and Edge (per user, no admin rights).

Registration consists of:
1. A host manifest JSON file (name, launcher path, allowed extension origins).
2. A registry key under HKEY_CURRENT_USER for each browser whose default value
   is the full path of that manifest.

When running from source, the launcher is a generated ``.bat`` file that runs
the virtual-environment Python interpreter; when frozen it is
``AutoTabSwitcherHost.exe`` next to the GUI executable.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from app.core.paths import (
    HOST_EXECUTABLE_NAME,
    NATIVE_HOST_NAME,
    ensure_dir,
    extension_dir,
    install_dir,
    is_frozen,
    native_host_dir,
)

logger = logging.getLogger(__name__)

BROWSER_REGISTRY_PATHS = {
    "chrome": rf"Software\Google\Chrome\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    "edge": rf"Software\Microsoft\Edge\NativeMessagingHosts\{NATIVE_HOST_NAME}",
}
HOST_DESCRIPTION = "AutoTabSwitcher native messaging host"
DEV_LAUNCHER_NAME = "autotabswitcher_host.bat"


def extension_id_from_public_key(public_key_b64: str) -> str:
    """Compute a Chromium extension ID from the manifest ``key`` (base64 DER public key)."""
    digest = hashlib.sha256(base64.b64decode(public_key_b64)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(char, 16)) for char in digest)


def extension_id_from_manifest(manifest_path: Optional[Path] = None) -> str:
    manifest_path = manifest_path or extension_dir() / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return extension_id_from_public_key(manifest["key"])


def build_host_manifest(host_path: Path, extension_ids: Iterable[str]) -> dict:
    return {
        "name": NATIVE_HOST_NAME,
        "description": HOST_DESCRIPTION,
        "path": str(host_path),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{ext_id}/" for ext_id in extension_ids],
    }


def build_dev_launcher(python_executable: Path, project_root: Path) -> str:
    """Batch file that runs the host from source. Must print nothing to stdout."""
    return (
        "@echo off\r\n"
        f'cd /d "{project_root}"\r\n'
        f'"{python_executable}" -m app.browser.native_host %*\r\n'
    )


@dataclass(frozen=True)
class RegistrationStatus:
    browser: str
    registered: bool
    manifest_path: Optional[str]
    detail: str


class NativeHostRegistrar:
    def __init__(
        self,
        manifest_dir: Optional[Path] = None,
        extension_manifest: Optional[Path] = None,
        registry=None,
    ) -> None:
        self._manifest_dir = manifest_dir or native_host_dir()
        self._extension_manifest = extension_manifest or extension_dir() / "manifest.json"
        if registry is None and sys.platform == "win32":
            import winreg

            registry = winreg
        self._winreg = registry

    @property
    def manifest_path(self) -> Path:
        return self._manifest_dir / f"{NATIVE_HOST_NAME}.json"

    def extension_id(self) -> str:
        return extension_id_from_manifest(self._extension_manifest)

    def host_launcher_path(self) -> Path:
        if is_frozen():
            return install_dir() / HOST_EXECUTABLE_NAME
        return self._manifest_dir / DEV_LAUNCHER_NAME

    def register(self, browsers: Iterable[str] = ("chrome", "edge")) -> list[RegistrationStatus]:
        ensure_dir(self._manifest_dir)
        launcher = self.host_launcher_path()
        if is_frozen():
            if not launcher.exists():
                raise FileNotFoundError(f"Native host executable not found: {launcher}")
        else:
            launcher.write_text(
                build_dev_launcher(Path(sys.executable), install_dir()), encoding="utf-8"
            )
        manifest = build_host_manifest(launcher, [self.extension_id()])
        self.manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        for browser in browsers:
            self._set_registry_value(BROWSER_REGISTRY_PATHS[browser], str(self.manifest_path))
            logger.info("Registered native host for %s -> %s", browser, self.manifest_path)
        return self.status()

    def unregister(self, browsers: Iterable[str] = ("chrome", "edge")) -> None:
        for browser in browsers:
            self._delete_registry_key(BROWSER_REGISTRY_PATHS[browser])
            logger.info("Unregistered native host for %s", browser)

    def status(self) -> list[RegistrationStatus]:
        return [self._status_for(browser) for browser in BROWSER_REGISTRY_PATHS]

    def needs_registration(self, browsers: Iterable[str] = ("chrome", "edge")) -> bool:
        wanted = set(browsers)
        return any(not s.registered for s in self.status() if s.browser in wanted)

    # ------------------------------------------------------------------ internals
    def _status_for(self, browser: str) -> RegistrationStatus:
        value = self._get_registry_value(BROWSER_REGISTRY_PATHS[browser])
        if value is None:
            return RegistrationStatus(browser, False, None, "Not registered")
        manifest_path = Path(value)
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return RegistrationStatus(browser, False, value, "Manifest file missing or invalid")
        host_path = Path(manifest.get("path", ""))
        if host_path != self.host_launcher_path() or not host_path.exists():
            return RegistrationStatus(browser, False, value, "Registered for a different install")
        expected_origin = f"chrome-extension://{self.extension_id()}/"
        if expected_origin not in manifest.get("allowed_origins", []):
            return RegistrationStatus(browser, False, value, "Extension ID not allowed")
        return RegistrationStatus(browser, True, value, "Registered")

    def _get_registry_value(self, key_path: str) -> Optional[str]:
        if self._winreg is None:
            return None
        try:
            with self._winreg.OpenKey(self._winreg.HKEY_CURRENT_USER, key_path) as key:
                value, _ = self._winreg.QueryValueEx(key, "")
                return str(value)
        except OSError:
            return None

    def _set_registry_value(self, key_path: str, value: str) -> None:
        if self._winreg is None:
            raise OSError("Native host registration requires Windows")
        with self._winreg.CreateKey(self._winreg.HKEY_CURRENT_USER, key_path) as key:
            self._winreg.SetValueEx(key, "", 0, self._winreg.REG_SZ, value)

    def _delete_registry_key(self, key_path: str) -> None:
        if self._winreg is None:
            return
        try:
            self._winreg.DeleteKey(self._winreg.HKEY_CURRENT_USER, key_path)
        except FileNotFoundError:
            pass
