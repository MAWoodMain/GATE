"""Run from the checkout with dbus-run-session -- /usr/bin/python3 tests/monitor_smoke.py."""
import subprocess
import sys
import time
from pathlib import Path
from gi.repository import GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate.service import call, proxy

process = subprocess.Popen([sys.executable, '-m', 'gate', 'service', '--demo', '--interval', '60',
                            '--no-control-api', '--ephemeral'])
try:
    loop = GLib.MainLoop()
    received = []
    def signal(_client, _sender, name, _args):
        if name == 'Changed':
            state = call(client, 'Monitor')
            supply = next(card for card in state['instruments'] if card['id'] == 'demo:power_supply')
            if state['commands'].get('test', {}).get('state') == 'succeeded' and any(
                    r['channel'] == 'set_voltage' and r['value'] == 3 for r in supply['readings']):
                received.append(state)
                loop.quit()
    for _ in range(60):
        try:
            client = proxy()
            if len(call(client, 'Snapshot')['instruments']) == 3:
                break
        except GLib.Error:
            pass
        time.sleep(.05)
    else:
        raise AssertionError('No simulated instruments')
    client.connect('g-signal', signal)
    call(client, 'Command', dict(action='static', instrument='demo:power_supply', voltage=3, request='test'))
    GLib.timeout_add_seconds(4, loop.quit)
    loop.run()
    assert received, 'No command notification before next scheduled tick'
    state = received[0]
    assert 'experiment_runs' not in state and 'experiments' not in state
    assert 'result' not in state['commands']['test']
    assert 'result' in call(client, 'Snapshot')['commands']['test']
    supply = next(card for card in state['instruments'] if card['id'] == 'demo:power_supply')
    assert any(r['channel'] == 'set_voltage' and r['value'] == 3 for r in supply['readings'])
    print('PASS: D-Bus change notification, compact monitor, manual readback and full snapshot')
finally:
    process.terminate()
    process.wait(timeout=5)
