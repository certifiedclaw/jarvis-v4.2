"""
main.py — JARVIS v4.1 Entry Point

Patches vs v4.0:
• Calls cfg.ensure_dirs() so data/ logs/ plugins/ exist before anything writes
• Calls cfg.configure_logging() for rotating file handler (FIX #3)
• Runs cfg.validate() at startup and shows a clear error dialog on bad config
• Starts the API server in a background thread if api.enabled is true
• Bumped version strings to 4.1.0
"""

import sys
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
os.chdir(_HERE)

from PySide6.QtWidgets import QApplication, QMessageBox

app = QApplication(sys.argv)
app.setApplicationName("JARVIS")
app.setApplicationVersion("4.1.0")
app.setQuitOnLastWindowClosed(False)

# Config — loads .env, interpolates env vars, creates dirs, sets up logging
from config import get_config
try:
    cfg = get_config()
except FileNotFoundError as e:
    QMessageBox.critical(None, "JARVIS — Config Error", str(e))
    sys.exit(1)

# FIX #2 — create runtime directories before anything tries to write to them
cfg.ensure_dirs()

# FIX #3 — rotating log handler
cfg.configure_logging()

import logging
log = logging.getLogger("main")
log.info("JARVIS v4.1 starting up")

# FIX #2 — validate config and bail early with a clear message
errors = cfg.validate()
if errors:
    msg = "JARVIS found problems in config.yaml:\n\n" + "\n".join(f"• {e}" for e in errors)
    QMessageBox.critical(None, "JARVIS — Config Error", msg)
    sys.exit(1)

# Theme
import themes
themes.apply(app, cfg.theme)

# API server — starts in background thread if enabled
from api_server import start_server as start_api_server

# Loading screen
from loading_screen import LoadingScreen

splash = LoadingScreen(cfg)


def on_init_done(ctx: dict) -> None:
    log.info("Init complete — launching main window")

    # Wire up API server now that agent is fully initialised
    agent = ctx.get("agent")
    if agent:
        start_api_server(agent, cfg)

    from main_window import MainWindow
    window = MainWindow(ctx)

    if cfg.is_first_run:
        from welcome_dialog import WelcomeDialog
        WelcomeDialog(cfg, voice=ctx.get("voice"), parent=window).exec()

    window.show()


splash.finished.connect(on_init_done)
splash.show()

log.info("Qt event loop starting")
sys.exit(app.exec())
