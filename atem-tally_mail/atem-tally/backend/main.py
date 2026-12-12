from __future__ import annotations

import asyncio
import signal
import threading
from contextlib import asynccontextmanager
from types import FrameType
from typing import Any, Callable, TypeAlias

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import FRONTEND_DIR, load_settings
from app.logging_config import configure_logging, logger
from app.routes import register_routes
from app.services.monitor import start_monitor
from app.state import DeviceRegistry, MonitorStateStore, PairingStore

settings = load_settings()
configure_logging(settings.log_level)
state = MonitorStateStore(settings.atem_ip or None)
pairings = PairingStore()
devices = DeviceRegistry(settings.devices)
stop_event = threading.Event()

SignalHandler: TypeAlias = (
	Callable[[int, FrameType | None], Any]
	| int
	| signal.Handlers
	| None
)


def _install_shutdown_logging() -> dict[signal.Signals, SignalHandler]:
	if threading.current_thread() is not threading.main_thread():
		logger.debug("Skipping shutdown signal hooks outside the main thread")
		return {}

	previous_handlers: dict[signal.Signals, SignalHandler] = {}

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


def _restore_shutdown_handlers(
	previous_handlers: dict[signal.Signals, SignalHandler],
) -> None:
	for shutdown_signal, previous_handler in previous_handlers.items():
		signal.signal(shutdown_signal, previous_handler)


@asynccontextmanager
async def lifespan(app: FastAPI):
	stop_event.clear()
	previous_handlers = _install_shutdown_logging()
	monitor_client, monitor_thread = start_monitor(settings, state, stop_event)
	app.state.atem_client = monitor_client
	app.state.device_registry = devices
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
		try:
			await asyncio.to_thread(monitor_thread.join, 2)
			if monitor_thread.is_alive():
				logger.error(
					"ATEM Tally shutdown timed out; monitor_alive=true stop_event=%s",
					stop_event.is_set(),
				)
			else:
				logger.info(
					"ATEM Tally stopped; monitor_alive=false stop_event=%s",
					stop_event.is_set(),
				)
		finally:
			_restore_shutdown_handlers(previous_handlers)


app = FastAPI(title="ATEM Tally", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
register_routes(app, state, settings, pairings, devices)

__all__ = ["app"]
