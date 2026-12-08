"""Worker handoff, graceful shutdown, and severity-preserving Railway logs."""
from __future__ import annotations
import asyncio
import json
import logging
import signal
import sys
import threading
import time
from datetime import datetime, timezone

LOCK_SQL = 'SELECT pg_try_advisory_lock(728410625)'

class ShutdownRequested(Exception):
    """Operator requested shutdown while starting, not a startup failure."""

class WorkerLockTimeout(RuntimeError):
    """Another database session retained the worker lock beyond the deadline."""

class RailwayFormatter(logging.Formatter):
    def format(self, record):
        level = 'error' if record.levelno >= logging.ERROR else 'warn' if record.levelno >= logging.WARNING else 'info' if record.levelno >= logging.INFO else 'debug'
        row = {'level': level, 'message': record.getMessage(), 'logger': record.name,
               'timestamp': datetime.fromtimestamp(record.created, timezone.utc).isoformat()}
        if record.exc_info:
            row['exception'] = self.formatException(record.exc_info)
        if record.stack_info:
            row['stack'] = self.formatStack(record.stack_info)
        return json.dumps(row, ensure_ascii=False)

def configure_logging():
    # Railway otherwise classifies even ordinary INFO written to stderr as errors.
    # Preserve severity and full exception details. Do not disable any logger.
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RailwayFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)

def install_shutdown_signals(stop):
    def request_stop(signum, frame):
        stop.set()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, request_stop)


def acquire_worker_lock(db, *, stop=None, timeout=120, interval=5, clock=time.monotonic):
    """Wait on the SAME database session; never access state before lock acquisition.

    Only a false try-lock result is retryable here. SQL/auth/network errors propagate.
    A time-bounded wait protects against a genuinely duplicate deployment.
    """
    if timeout < 0 or interval <= 0:
        raise ValueError('Invalid worker lock timing')
    stop = stop if stop is not None else threading.Event()
    started = clock()
    waited = False
    while True:
        if stop.is_set():
            raise ShutdownRequested('Shutdown requested during database handoff')
        if waited and clock() - started >= timeout:
            raise WorkerLockTimeout('Database worker lock still held after waiting; check for another running bot using this database. No state was changed.')
        if db.execute(LOCK_SQL).fetchone()[0]:
            logging.info('Database worker lock acquired%s', ' after deployment handoff' if waited else '')
            return
        remaining = timeout - (clock() - started)
        if remaining <= 0:
            raise WorkerLockTimeout('Database worker lock still held; check for another running bot using this database. No state was changed.')
        if not waited:
            logging.info('Previous database worker still active; waiting for safe handoff (up to %s seconds)', timeout)
        waited = True
        if stop.wait(min(interval, remaining)):
            raise ShutdownRequested('Shutdown requested during database handoff')


async def durable_call(fn):
    """Cancellation must not release the caller's async lock during a DB write."""
    job = asyncio.create_task(asyncio.to_thread(fn))
    try:
        return await asyncio.shield(job)
    except asyncio.CancelledError:
        await job
        raise

async def run_client(client, token, stop, loops):
    """On SIGTERM close gateway and stop periodic workers before DB teardown.

    The caller closes the Store only after asyncio.run has also cancelled and
    joined remaining event handlers and shut down the default executor.
    """
    async def await_stop():
        while not stop.is_set():
            await asyncio.sleep(.25)
    if stop.is_set():
        return
    async with client:
        gateway = asyncio.create_task(client.start(token), name='question-bot-gateway')
        watcher = asyncio.create_task(await_stop(), name='question-bot-shutdown')
        try:
            done, _ = await asyncio.wait((gateway, watcher), return_when=asyncio.FIRST_COMPLETED)
            if gateway in done:
                await gateway  # Preserve actual login, setup or gateway failures.
            else:
                logging.info('Shutdown requested; stopping gateway and background workers')
        finally:
            watcher.cancel()
            if not gateway.done():
                gateway.cancel()
            await asyncio.gather(watcher, gateway, return_exceptions=True)
            active = []
            for loop in loops:
                task = loop.get_task()
                if task is not None and not task.done():
                    loop.cancel()
                    active.append(task)
            if active:
                results = await asyncio.gather(*active, return_exceptions=True)
                for result in results:
                    if isinstance(result, BaseException) and not isinstance(result, asyncio.CancelledError):
                        logging.error('Background worker failed during shutdown', exc_info=(type(result), result, result.__traceback__))
