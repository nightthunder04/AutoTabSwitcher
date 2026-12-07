"""Registers the native messaging host with every supported browser (per user, no admin rights).

Registration consists of:
1. Two host manifest JSON files - one for Chromium-based browsers (allowed
   extension *origins*) and one for Firefox (allowed extension *ids*).
2. A registry key under HKEY_CURRENT_USER for each browser family whose
   default value is the full path of the matching manifest. Opera and Vivaldi
   read Google Chrome's key; Brave and other Chromium builds have their own.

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
    "brave": rf"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    "chromium": rf"Software\Chromium\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    "firefox": rf"Software\Mozilla\NativeMessagingHosts\{NATIVE_HOST_NAME}",
}
REGISTRATION_TARGETS = tuple(BROWSER_REGISTRY_PATHS)
FIREFOX_TARGETS = frozenset({"firefox"})
REGISTRATION_TARGET_NAMES = {
    "chrome": "Chrome / Opera / Vivaldi",
    "edge": "Edge",
    "brave": "Brave",
    "chromium": "Chromium",
    "firefox": "Firefox",
}
HOST_DESCRIPTION = "AutoTabSwitcher native messaging host (Workspace Assistant extension)"
DEV_LAUNCHER_NAME = "autotabswitcher_host.bat"


def extension_id_from_public_key(public_key_b64: str) -> str:
    """Compute a Chromium extension ID from the manifest ``key`` (base64 DER public key)."""
    digest = hashlib.sha256(base64.b64decode(public_key_b64)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(char, 16)) for char in digest)


def extension_id_from_manifest(manifest_path: Optional[Path] = None) -> str:
    manifest_path = manifest_path or extension_dir() / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return extension_id_from_public_key(manifest["key"])


def gecko_id_from_manifest(manifest_path: Optional[Path] = None) -> str:
    """The Firefox add-on id declared in ``browser_specific_settings.gecko.id``."""
    manifest_path = manifest_path or extension_dir() / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return manifest["browser_specific_settings"]["gecko"]["id"]


def build_host_manifest(host_path: Path, extension_ids: Iterable[str]) -> dict:
    """Manifest for Chromium-based browsers."""
    return {
        "name": NATIVE_HOST_NAME,
        "description": HOST_DESCRIPTION,
        "path": str(host_path),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{ext_id}/" for ext_id in extension_ids],
    }


def build_firefox_host_manifest(host_path: Path, gecko_ids: Iterable[str]) -> dict:
    """Manifest for Firefox, which lists add-on ids instead of origins."""
    return {
        "name": NATIVE_HOST_NAME,
        "description": HOST_DESCRIPTION,
        "path": str(host_path),
        "type": "stdio",
        "allowed_extensions": list(gecko_ids),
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

    @property
    def firefox_manifest_path(self) -> Path:
        return self._manifest_dir / f"{NATIVE_HOST_NAME}.firefox.json"

    def manifest_path_for(self, target: str) -> Path:
        return self.firefox_manifest_path if target in FIREFOX_TARGETS else self.manifest_path

    def extension_id(self) -> str:
        return extension_id_from_manifest(self._extension_manifest)

    def gecko_id(self) -> str:
        return gecko_id_from_manifest(self._extension_manifest)

    def host_launcher_path(self) -> Path:
        if is_frozen():
            return install_dir() / HOST_EXECUTABLE_NAME
        return self._manifest_dir / DEV_LAUNCHER_NAME

    def register(self, browsers: Iterable[str] = REGISTRATION_TARGETS) -> list[RegistrationStatus]:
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
        firefox_manifest = build_firefox_host_manifest(launcher, [self.gecko_id()])
        self.firefox_manifest_path.write_text(json.dumps(firefox_manifest, indent=2), encoding="utf-8")
        for browser in browsers:
            target_manifest = self.manifest_path_for(browser)
            self._set_registry_value(BROWSER_REGISTRY_PATHS[browser], str(target_manifest))
            logger.info("Registered native host for %s -> %s", browser, target_manifest)
        return self.status()

    def unregister(self, browsers: Iterable[str] = REGISTRATION_TARGETS) -> None:
        for browser in browsers:
            self._delete_registry_key(BROWSER_REGISTRY_PATHS[browser])
            logger.info("Unregistered native host for %s", browser)

    def status(self) -> list[RegistrationStatus]:
        return [self._status_for(browser) for browser in BROWSER_REGISTRY_PATHS]

    def needs_registration(self, browsers: Iterable[str] = REGISTRATION_TARGETS) -> bool:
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
        if browser in FIREFOX_TARGETS:
            if self.gecko_id() not in manifest.get("allowed_extensions", []):
                return RegistrationStatus(browser, False, value, "Extension ID not allowed")
        else:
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
