"""Deployment lifecycle regression tests. PostgreSQL session is simulated unless a dedicated test URL is provided."""
import asyncio
import io
import json
import logging
import os
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch, Mock

import core
import lifecycle


class FakeSession:
    def __init__(self, results=(), error=None):
        self.results = iter(results)
        self.error = error
        self.calls = []
        self.closed = False
    def execute(self, query, args=None):
        self.calls.append(query)
        if query == lifecycle.LOCK_SQL:
            if self.error:
                raise self.error
            return types.SimpleNamespace(fetchone=lambda: (next(self.results),))
        return types.SimpleNamespace(fetchone=lambda: None)
    def close(self):
        self.closed = True


class FakeClock:
    def __init__(self):
        self.value = 0
        self.stopped = False
    def __call__(self):
        return self.value
    def is_set(self):
        return self.stopped
    def wait(self, delay):
        self.value += delay
        return self.stopped


class LockTests(unittest.TestCase):
    def test_immediate_lock(self):
        db = FakeSession([True])
        lifecycle.acquire_worker_lock(db)
        self.assertEqual(db.calls, [lifecycle.LOCK_SQL])

    def test_wait_then_acquire_without_reconnecting(self):
        db = FakeSession([False, False, True]); clock = FakeClock()
        with self.assertLogs(level='INFO') as logs:
            lifecycle.acquire_worker_lock(db, stop=clock, clock=clock)
        self.assertEqual(clock.value, 10)
        self.assertEqual(db.calls, [lifecycle.LOCK_SQL]*3)
        self.assertTrue(all('INFO' in line for line in logs.output))

    def test_busy_lock_timeout_is_not_success(self):
        db = FakeSession([False]*20); clock = FakeClock()
        with self.assertRaises(lifecycle.WorkerLockTimeout):
            lifecycle.acquire_worker_lock(db, stop=clock, timeout=12, interval=5, clock=clock)
        self.assertEqual(clock.value, 12)
        self.assertEqual(db.calls, [lifecycle.LOCK_SQL]*3)

    def test_stop_interrupts_lock_wait(self):
        db = FakeSession([False]); clock = FakeClock()
        def stop_after_wait(delay):
            clock.stopped = True
            return True
        clock.wait = stop_after_wait
        with self.assertRaises(lifecycle.ShutdownRequested):
            lifecycle.acquire_worker_lock(db, stop=clock, clock=clock)
        self.assertEqual(db.calls, [lifecycle.LOCK_SQL])

    def test_sql_errors_propagate_instead_of_retrying(self):
        db = FakeSession(error=OSError('connection lost'))
        with self.assertRaisesRegex(OSError, 'connection lost'):
            lifecycle.acquire_worker_lock(db)
        self.assertEqual(db.calls, [lifecycle.LOCK_SQL])

    def test_store_closes_losing_session_without_reading_state(self):
        db = FakeSession([False]); driver = types.SimpleNamespace(connect=Mock(return_value=db))
        with patch.dict('sys.modules', {'psycopg': driver}):
            with self.assertRaises(lifecycle.WorkerLockTimeout):
                core.Store(url='mock', lock_timeout=0)
        self.assertTrue(db.closed)
        self.assertEqual(db.calls, [lifecycle.LOCK_SQL])

    def test_store_acquires_before_any_state_read_or_write(self):
        db = FakeSession([False, True]); driver = types.SimpleNamespace(connect=Mock(return_value=db))
        with patch.dict('sys.modules', {'psycopg': driver}):
            store = core.Store(url='mock', retry_interval=.001)
            self.assertEqual(db.calls[:2], [lifecycle.LOCK_SQL]*2)
            self.assertIn('CREATE TABLE', db.calls[2])
            self.assertEqual(len(store.state['questions']), 365)
            store.close(); store.close()
        self.assertTrue(db.closed)
        driver.connect.assert_called_once_with('mock',autocommit=True,connect_timeout=10)

    def test_store_closes_if_migration_fails(self):
        db = FakeSession([True]); driver = types.SimpleNamespace(connect=Mock(return_value=db))
        with patch.dict('sys.modules', {'psycopg': driver}), patch.object(core, 'migrate', side_effect=ValueError('invalid state')):
            with self.assertRaisesRegex(ValueError, 'invalid state'):
                core.Store(url='mock')
        self.assertTrue(db.closed)

    def test_sqlite_state_preserved_on_close_and_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = core.Store(tmp+'/state'); db.state['settings']['days'] = 72; db.save(); db.close()
            with self.assertRaisesRegex(RuntimeError, 'closed'):
                db.save()
            db = core.Store(tmp+'/state'); self.assertEqual(db.state['settings']['days'],72); db.close()

    @unittest.skipUnless(os.getenv('GTK_TEST_POSTGRES_URL'), 'Requires separate test PostgreSQL database')
    def test_real_postgres_session_handoff(self):
        # Only takes/relinquishes the advisory lock. Never touches bot tables.
        import psycopg
        with psycopg.connect(os.environ['GTK_TEST_POSTGRES_URL'],autocommit=True) as first, psycopg.connect(os.environ['GTK_TEST_POSTGRES_URL'],autocommit=True) as second:
            lifecycle.acquire_worker_lock(first,timeout=0)
            with self.assertRaises(lifecycle.WorkerLockTimeout):
                lifecycle.acquire_worker_lock(second,timeout=0)
            first.close()
            lifecycle.acquire_worker_lock(second,timeout=5,interval=.05)


class LogTests(unittest.TestCase):
    def test_structured_levels_and_tracebacks_preserved(self):
        fmt = lifecycle.RailwayFormatter()
        for level,expected in ((logging.INFO,'info'),(logging.WARNING,'warn'),(logging.ERROR,'error')):
            record = logging.LogRecord('test',level,'f',1,'Test %s',('message',),None)
            result = json.loads(fmt.format(record))
            self.assertEqual(result['level'],expected)
            self.assertEqual(result['message'],'Test message')
        try:
            raise RuntimeError('actual failure')
        except RuntimeError:
            import sys
            record = logging.LogRecord('test',logging.ERROR,'f',1,'Failed',(),sys.exc_info())
            result = json.loads(fmt.format(record))
            self.assertIn('RuntimeError: actual failure',result['exception'])
            self.assertNotIn('\n',fmt.format(record))


class FakeClient:
    def __init__(self, error=None):
        self.events = []; self.error = error
    async def __aenter__(self):
        self.events.append('enter'); return self
    async def __aexit__(self,*args):
        self.events.append('closed')
    async def start(self,token):
        self.events.append('start')
        if self.error:raise self.error
        try:await asyncio.Future()
        finally:self.events.append('gateway stopped')


class ShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_signal_closes_gateway_and_joins_workers(self):
        stop = threading.Event(); client = FakeClient(); events=[]
        async def worker():
            try:await asyncio.Future()
            finally:events.append('stopped')
        task=asyncio.create_task(worker())
        loop=types.SimpleNamespace(get_task=lambda:task,cancel=task.cancel)
        asyncio.get_running_loop().call_later(.02,stop.set)
        await lifecycle.run_client(client,'unused',stop,[loop])
        self.assertEqual(client.events,['enter','start','gateway stopped','closed'])
        self.assertEqual(events,['stopped']); self.assertTrue(task.done())

    async def test_login_failure_is_not_hidden(self):
        client=FakeClient(ValueError('bad token'))
        with self.assertRaisesRegex(ValueError,'bad token'):
            await lifecycle.run_client(client,'unused',threading.Event(),[])
        self.assertEqual(client.events,['enter','start','closed'])

    async def test_preexisting_shutdown_does_not_login(self):
        stop=threading.Event();stop.set();client=FakeClient()
        await lifecycle.run_client(client,'unused',stop,[])
        self.assertEqual(client.events,[])

    async def test_cancelled_write_finishes_before_caller_releases_lock(self):
        started=threading.Event(); release=threading.Event(); completed=threading.Event()
        lock=asyncio.Lock()
        def write():
            started.set();release.wait(2);completed.set()
        async def persist():
            async with lock:
                await lifecycle.durable_call(write)
        task=asyncio.create_task(persist())
        self.assertTrue(await asyncio.to_thread(started.wait,1))
        task.cancel();await asyncio.sleep(.02)
        self.assertTrue(lock.locked());self.assertFalse(task.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertTrue(completed.is_set());self.assertFalse(lock.locked())

if __name__=='__main__':unittest.main()
