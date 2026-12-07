"""AutoTabSwitcher entry point.

Usage:
    python -m app.main                 start the dashboard
    python -m app.main --minimized     start hidden in the system tray (used by autostart)
    python -m app.main --register-host register the native messaging host and exit
    python -m app.main --unregister-host
    python -m app.main --quit          ask a running instance to exit cleanly
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import sys
from pathlib import Path

if __package__ in (None, ""):  # executed as a script (e.g. by the Windows Run key)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app import __version__  # noqa: E402
from app.core.logging_setup import configure_logging  # noqa: E402
from app.core.paths import APP_NAME, local_data_dir  # noqa: E402

logger = logging.getLogger("app.main")

INSTANCE_CONNECT_TIMEOUT_MS = 500


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="Rotate browser tabs while the PC is idle.")
    parser.add_argument("--minimized", action="store_true", help="start hidden in the system tray")
    parser.add_argument("--register-host", action="store_true", help="register the native host and exit")
    parser.add_argument("--unregister-host", action="store_true", help="remove the native host registration and exit")
    parser.add_argument("--quit", action="store_true", help="ask the running instance to exit, then exit")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return parser.parse_args(argv)


def instance_server_name() -> str:
    """Unique per user *and* data folder, so isolated test instances don't collide."""
    digest = hashlib.sha1(str(local_data_dir()).lower().encode("utf-8")).hexdigest()[:12]
    return f"{APP_NAME}-{digest}"


INSTANCE_COMMANDS = (b"show", b"quit")


def notify_running_instance(name: str, command: bytes = b"show") -> bool:
    """Send a command to an already-running instance. Returns True if one answered."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(INSTANCE_CONNECT_TIMEOUT_MS):
        return False
    socket.write(command + b"\n")
    socket.waitForBytesWritten(INSTANCE_CONNECT_TIMEOUT_MS)
    socket.disconnectFromServer()
    return True


def run_registration_command(args: argparse.Namespace) -> int:
    from app.browser.host_registration import NativeHostRegistrar

    registrar = NativeHostRegistrar()
    if args.unregister_host:
        registrar.unregister()
        print("Native messaging host unregistered for all browsers.")
        return 0
    for status in registrar.register():
        print(f"{status.browser:>8}: {status.detail} ({status.manifest_path})")
    print(f"Extension ID (Chromium browsers): {registrar.extension_id()}")
    print(f"Extension ID (Firefox):           {registrar.gecko_id()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(sys.argv[1:] if argv is None else argv)
    configure_logging("app.log", console=False)

    if args.register_host or args.unregister_host:
        return run_registration_command(args)

    qt_app = QApplication(sys.argv[:1])
    qt_app.setApplicationName(APP_NAME)
    qt_app.setApplicationVersion(__version__)
    qt_app.setStyle("Fusion")

    server_name = instance_server_name()
    if args.quit:
        sent = notify_running_instance(server_name, b"quit")
        logger.info("Quit request %s", "sent" if sent else "not sent: no running instance")
        return 0 if sent else 1
    if notify_running_instance(server_name):
        logger.info("Another instance is already running; asked it to show itself")
        return 0
    QLocalServer.removeServer(server_name)
    instance_server = QLocalServer()
    instance_server.listen(server_name)

    from app.application import AutoTabSwitcherApp

    try:
        controller = AutoTabSwitcherApp(qt_app)
    except OSError as error:
        logger.exception("Startup failed")
        QMessageBox.critical(None, APP_NAME, f"AutoTabSwitcher could not start:\n{error}")
        return 1

    def on_instance_connection() -> None:
        connection = instance_server.nextPendingConnection()
        if connection is None:
            return

        def on_command() -> None:
            while connection.canReadLine():
                command = bytes(connection.readLine().data()).strip()
                if command not in INSTANCE_COMMANDS:
                    continue
                logger.info("Received %r from another instance", command.decode())
                if command == b"quit":
                    controller.window.quit_application()
                else:
                    controller.window.show_and_raise()

        connection.readyRead.connect(on_command)
        connection.disconnected.connect(connection.deleteLater)
        on_command()  # data may already have arrived before the signal was connected

    instance_server.newConnection.connect(on_instance_connection)
    controller.start(start_minimized=args.minimized)

    def log_unhandled(exc_type, exc_value, exc_traceback) -> None:
        logger.critical("Unhandled exception", exc_info=(exc_type, exc_value, exc_traceback))

    sys.excepthook = log_unhandled
    exit_code = qt_app.exec()
    controller.shutdown()
    instance_server.close()
    logger.info("Exited with code %s", exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
