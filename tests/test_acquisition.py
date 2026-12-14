import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from gate.engine import Engine
from gate.model import Reading


class Meter:
    category = "multimeter"
    simulated = False

    def __init__(self, name, wait=lambda: None):
        self.id = self.name = name
        self.transport = object()
        self.wait = wait
        self.close = Mock()

    def read(self):
        self.wait()
        return [Reading("voltage", 2., "V")]


@patch("gate.discovery.BUILTIN_DRIVERS", (Meter,))
class AcquisitionTests(unittest.TestCase):
    def test_overlapping_windows_same_tick_order_and_error_isolation(self):
        barrier = threading.Barrier(3, timeout=2)
        def fail():
            barrier.wait()
            raise TimeoutError()
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(3) as pool:
            engine = Engine(experiment_directory=folder)
            bad = Meter('bad', fail)
            engine.instruments = {'a': Meter('a', barrier.wait), 'bad': bad, 'b': Meter('b', barrier.wait)}
            path = Path(folder)/'samples.sqlite'
            engine.command('record', {'path': str(path)})
            engine.cycle(pool)
            engine.command('stop_recording', {})
            state = engine.snapshot()
            self.assertEqual([c['id'] for c in state['instruments']], ['a', 'bad', 'b'])
            self.assertEqual(state['instruments'][1]['error'], 'TimeoutError')
            self.assertEqual(list(engine.instruments), ['a', 'b'])
            bad.close.assert_called_once()
            db = sqlite3.connect(path)
            try:
                rows = db.execute('SELECT tick_ns,read_start_ns,read_end_ns,quality FROM samples ORDER BY rowid').fetchall()
                self.assertEqual([r[3] for r in rows], ['ok', 'error', 'ok'])
                self.assertEqual(len(set(r[0] for r in rows)), 1)
                self.assertLessEqual(max(r[1] for r in rows), min(r[2] for r in rows))
            finally:
                db.close()

    def test_shared_transport_and_plugin_are_serialized(self):
        class Plugin(Meter):
            pass
        threads = []
        def observe():
            threads.append(threading.current_thread())
        a, b, c = Meter('a', observe), Meter('b', observe), Plugin('c', observe)
        b.transport = a.transport
        engine = Engine()
        engine.instruments = dict(a=a, b=b, c=c)
        with ThreadPoolExecutor(3) as pool:
            engine.cycle(pool)
        self.assertIsNot(threads[0], threading.current_thread())
        self.assertEqual(threads[1:], [threading.current_thread()]*2)

    def test_disconnect_waits_for_read_and_does_not_republish(self):
        started, release = threading.Event(), threading.Event()
        def hold():
            started.set()
            release.wait(3)
        engine = Engine(60)
        a = Meter('a', hold)
        engine.instruments = dict(a=a, b=Meter('b'))
        engine.start()
        try:
            self.assertTrue(started.wait(2))
            engine.submit('disconnect', instrument='a', request='disconnect')
            self.assertEqual(engine.command_status('disconnect')['state'], 'queued')
            a.close.assert_not_called()
            release.set()
            self.assertEqual(engine.command_status('disconnect', 2)['state'], 'succeeded')
            self.assertEqual([c['id'] for c in engine.snapshot()['instruments']], ['b'])
        finally:
            release.set()
            engine.close()
        a.close.assert_called_once()

    def test_overrun_restarts_without_idle_interval_and_clears(self):
        engine = Engine(1)
        now = [0.]
        def delay():
            if engine.tick == 0:
                now[0] += 1.5
            else:
                self.assertTrue(engine.snapshot()['overrun'])
                engine.stop_event.set()
        engine.instruments = {'a': Meter('a', delay)}
        with patch('gate.engine.time.monotonic', side_effect=lambda: now[0]), \
             patch('gate.engine.time.monotonic_ns', side_effect=lambda: int(now[0]*1e9)), \
             patch.object(engine.wake_event, 'wait') as wait:
            engine.run()
        self.assertEqual(wait.call_args_list[0].args[0], 0)
        self.assertFalse(engine.snapshot()['overrun'])
        self.assertEqual(engine.tick, 2)

    def test_manual_output_refresh_before_long_interval(self):
        engine = Engine(60)
        engine.command('demo', {})
        refreshed = threading.Event()
        supply = engine.instruments['demo:power_supply']
        original = supply.read
        def read():
            if supply.voltage == 3:
                refreshed.set()
            return original()
        supply.read = read
        engine.start()
        try:
            engine.submit('static', instrument=supply.id, voltage=3, request='set')
            self.assertEqual(engine.command_status('set', 2)['state'], 'succeeded')
            self.assertTrue(refreshed.wait(2))
        finally:
            engine.close()
