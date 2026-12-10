from __future__ import annotations

import threading
import signal
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import FRONTEND_DIR, load_settings
from app.logging_config import configure_logging, logger
from app.routes import register_routes
from app.services.monitor import start_monitor
from app.state import MonitorStateStore, PairingStore

settings = load_settings()
configure_logging(settings.log_level)
state = MonitorStateStore(settings.atem_ip or None)
pairings = PairingStore()
stop_event = threading.Event()


def _install_shutdown_logging() -> dict[signal.Signals, object]:
	if threading.current_thread() is not threading.main_thread():
		logger.debug("Skipping shutdown signal hooks outside the main thread")
		return {}

	previous_handlers: dict[signal.Signals, object] = {}

	for shutdown_signal in (signal.SIGINT, signal.SIGTERM):
		previous_handler = signal.getsignal(shutdown_signal)
		previous_handlers[shutdown_signal] = previous_handler

		def log_signal(signum, frame, previous_handler=previous_handler):
			logger.warning(
				"Shutdown signal received: %s (%s)",
				signum,
				signal.Signals(signum).name,
			)
			if callable(previous_handler):
				previous_handler(signum, frame)

		signal.signal(shutdown_signal, log_signal)

	return previous_handlers


def _restore_shutdown_handlers(previous_handlers: dict[signal.Signals, object]) -> None:
	for shutdown_signal, previous_handler in previous_handlers.items():
		signal.signal(shutdown_signal, previous_handler)


@asynccontextmanager
async def lifespan(app: FastAPI):
	stop_event.clear()
	previous_handlers = _install_shutdown_logging()
	monitor_thread = start_monitor(settings, state, stop_event)
	logger.info("ATEM Tally started")
	try:
		yield
	except BaseException:
		logger.exception("Application lifespan exited because of an exception")
		raise
	finally:
		logger.warning(
			"Application shutdown started; stop_event=%s monitor_alive=%s",
			stop_event.is_set(),
			monitor_thread.is_alive(),
		)
		stop_event.set()
		monitor_thread.join(timeout=2)
		logger.info(
			"ATEM Tally stopped; monitor_alive=%s stop_event=%s",
			monitor_thread.is_alive(),
			stop_event.is_set(),
		)
		_restore_shutdown_handlers(previous_handlers)


app = FastAPI(title="ATEM Tally", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
register_routes(app, state, settings, pairings)

__all__ = ["app"]
