import json
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
from gate.control import ControlServer, MAX_COMMAND_BYTES
from gate.engine import Engine
from gate.model import Reading

class ControlTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.engine = Engine(.1, experiment_directory=self.folder.name + '/runs')
        self.engine.submit('demo')
        self.engine.start()
        self.control = ControlServer(self.engine, port=0, directory=self.folder.name)
        self.control.start()
        self.wait(lambda: len(self.engine.snapshot()['instruments']) == 3)
    def tearDown(self):
        self.control.close()
        self.engine.close()
        self.folder.cleanup()
    def wait(self, predicate):
        for _ in range(60):
            result = predicate()
            if result:
                return result
            time.sleep(.025)
        raise AssertionError('Timed out waiting for acquisition result')
    def request(self, path, body=None, token=True, headers=None, raw=False):
        request_headers = {'Authorization': 'Bearer '+self.control.token} if token else {}
        if body is not None:
            request_headers['Content-Type'] = 'application/json'
        request_headers.update(headers or {})
        payload = body if raw else json.dumps(body).encode() if body is not None else None
        request = Request(self.control.manifest['url']+path, data=payload, headers=request_headers)
        try:
            with urlopen(request, timeout=2) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)
    def completed(self, identifier):
        return self.wait(lambda: (result if result.get('state') in ('succeeded','failed') else None)
                         if (result := self.request('/v1/commands/'+identifier)[1]) else None)
    def test_authenticated_inspection_and_private_discovery(self):
        self.assertEqual(self.request('/v1/instruments', token=False)[0],401)
        self.assertEqual(self.request('/v1/health',headers={'Host':'attacker.example'})[0],403)
        self.assertEqual(self.request('/v1/health',headers={'Origin':'https://attacker.example'})[0],403)
        from gate.client import GateClient
        self.assertEqual(GateClient(self.control.path).request('/v1/health')['api_version'],1)
        status,body = self.request('/v1/instruments')
        self.assertEqual(status,200)
        self.assertEqual(len(body['instruments']),3)
        status,device = self.request('/v1/instruments/'+quote('demo:power_supply',safe=''))
        self.assertEqual(status,200)
        self.assertEqual(device['category'],'power_supply')
        self.assertEqual(os.stat(self.control.path).st_mode & 0o777,0o600)
        self.assertEqual(self.control.server.server_address[0],'127.0.0.1')
    def test_client_waits_for_completion_without_repeated_requests(self):
        from threading import Event
        from unittest.mock import patch
        from gate.client import GateClient
        client = GateClient(self.control.path)
        waiting = Event()
        wait_for = self.engine.command_finished.wait_for

        def signal_waiter(*args):
            waiting.set()
            return wait_for(*args)

        def command(action, args):
            if not waiting.wait(1):
                raise AssertionError('Client did not wait for command completion')
            return 'done'

        with patch.object(self.engine.command_finished, 'wait_for', signal_waiter), \
             patch.object(self.engine, 'command', command), \
             patch.object(client, 'request', wraps=client.request) as requests:
            self.assertEqual(client.command('demo')['result'], 'done')
            self.assertEqual(requests.call_count, 2)
        with self.assertRaises(RuntimeError):
            client.command('static', instrument='missing', voltage=1)

    def test_bounded_status_wait_and_legacy_client(self):
        from threading import Event
        from unittest.mock import patch
        from gate.client import GateClient
        release = Event()
        with patch.object(self.engine, 'command', lambda *args: release.wait(2)):
            _, accepted = self.request('/v1/commands', dict(action='demo'))
            path = accepted['status_url']
            try:
                for invalid in ('-1', '2001', 'bad'):
                    self.assertEqual(self.request(path, headers={'X-GATE-Wait-Ms':invalid})[0], 400)
                self.assertIn(self.request(path, headers={'X-GATE-Wait-Ms':'5'})[1]['state'],
                              ('queued', 'running'))
            finally:
                release.set()
            self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        legacy = self.control.manifest.copy()
        del legacy['max_command_wait_ms']
        self.control.path.write_text(json.dumps(legacy))
        client = GateClient(self.control.path)
        with patch.object(client, 'request', wraps=client.request) as requests:
            self.assertEqual(client.command('settings', interval=1)['state'], 'succeeded')
            self.assertEqual(requests.call_args.kwargs['wait_ms'], 0)

    def test_experiment_api(self):
        status, body = self.request('/v1/experiments')
        self.assertEqual(status, 200)
        definition = body['experiments']['buck_converter']
        definition['id'] = 'custom_converter'
        _, accepted = self.request('/v1/commands', dict(action='save_experiment', experiment=definition))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        _, accepted = self.request('/v1/commands', dict(action='check_experiment', experiment='custom_converter',
            bindings={'supply': 'demo:power_supply'}))
        result = self.completed(accepted['id'])
        self.assertEqual(result['state'], 'succeeded')
        self.assertFalse(result['result']['compatible'])
        self.assertEqual(result['result']['errors'], ['load: no instrument assigned'])
        _, accepted = self.request('/v1/commands', dict(action='delete_experiment', experiment='custom_converter'))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        self.assertNotIn('custom_converter', self.request('/v1/experiments')[1]['experiments'])

    def test_generic_range_api(self):
        _, meter = self.request('/v1/instruments/demo%3Amultimeter')
        self.assertEqual(meter['range_controls'][0]['id'], 'voltage_dc')
        _, accepted = self.request('/v1/commands', dict(action='select_range', instrument='demo:multimeter',
                                                       control='voltage_dc', range='1'))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        self.wait(lambda: self.request('/v1/instruments/demo%3Amultimeter')[1]['readings'][0]['quality'] == 'overload')
        _, accepted = self.request('/v1/commands', dict(action='select_range', instrument='demo:multimeter',
                                                       control='voltage_dc', range='invalid'))
        self.assertEqual(self.completed(accepted['id'])['state'], 'failed')
        _, meter = self.request('/v1/instruments/demo%3Amultimeter')
        self.assertEqual(meter['settings']['ranges'], {'voltage_dc': '1'})

    def test_experiment_run_commands_and_history_endpoint(self):
        _, accepted = self.request('/v1/commands', dict(action='demo_experiment'))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        _, accepted = self.request('/v1/commands', dict(action='start_experiment', experiment='buck_converter',
            test='efficiency', bindings={'supply':'demo:converter_supply', 'load':'demo:electronic_load'},
            parameters={'input_start_v':8., 'input_stop_v':8., 'load_stop_a':.1, 'settle_s':10.},
            enable_outputs=True, wiring_confirmed=True))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        status, state = self.request('/v1/experiment-runs')
        self.assertEqual(status, 200)
        self.assertEqual(state['active']['state'], 'running')
        _, accepted = self.request('/v1/commands', dict(action='cancel_experiment'))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        self.assertEqual(self.request('/v1/experiment-runs')[1]['runs'][0]['state'], 'cancelled')

    def test_large_declarative_definition_payload(self):
        from gate.procedures import load_template
        definition = self.request('/v1/experiments')[1]['experiments']['buck_converter']
        definition['id'] = 'large_definition'
        definition['tests'] = {}
        for index in range(8):
            spec = load_template('capture')
            spec['description'] = 'Description ' + 'x'*1900
            definition['tests'][f'test_{index}'] = spec
        body = dict(action='save_experiment', experiment=definition)
        self.assertGreater(len(json.dumps(body)), 16384)
        status, accepted = self.request('/v1/commands', body)
        self.assertEqual(status, 202)
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')

    def test_sequence_api_preflight_and_cancellation(self):
        _, accepted = self.request('/v1/commands', dict(action='demo_experiment'))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        command = dict(action='start_experiment_sequence', experiment='buck_converter',
            bindings={'supply':'demo:converter_supply', 'load':'demo:electronic_load'},
            tests=[dict(test='efficiency', parameters={'settle_s':10.}),
                   dict(test='maximum_output_current', parameters={'settle_s':10.})],
            enable_outputs=True, wiring_confirmed=True)
        _, accepted = self.request('/v1/commands', command)
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        sequence = self.request('/v1/experiment-runs')[1]['sequence']
        self.assertEqual(sequence['state'], 'running')
        self.assertEqual([test['state'] for test in sequence['tests']], ['running', 'pending'])
        _, accepted = self.request('/v1/commands', dict(action='cancel_experiment'))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        sequence = self.request('/v1/experiment-runs')[1]['sequence']
        self.assertEqual([test['state'] for test in sequence['tests']], ['cancelled', 'skipped'])

    def test_commands_complete_or_fail_and_update_live_state(self):
        status,accepted = self.request('/v1/commands',dict(action='static',instrument='demo:power_supply',voltage=5))
        self.assertEqual(status,202)
        self.assertEqual(self.completed(accepted['id'])['state'],'succeeded')
        self.wait(lambda: any(d['id']=='demo:power_supply' and d['readings'][0]['value']==5
                             for d in self.engine.snapshot()['instruments']))
        status,accepted = self.request('/v1/commands',dict(action='static',instrument='missing',voltage=5))
        self.assertEqual(self.completed(accepted['id'])['state'],'failed')
    def test_commands_stay_responsive_at_long_sampling_intervals(self):
        _,accepted=self.request('/v1/commands',dict(action='settings',interval=10))
        self.assertEqual(self.completed(accepted['id'])['state'],'succeeded')
        started=time.monotonic()
        _,accepted=self.request('/v1/commands',dict(action='static',instrument='demo:power_supply',voltage=2))
        self.assertEqual(self.completed(accepted['id'])['state'],'succeeded')
        self.assertLess(time.monotonic()-started,1)

    def test_validation_and_raw_commands_are_opt_in(self):
        self.assertEqual(self.request('/v1/commands',dict(action='unknown'))[0],400)
        self.assertEqual(self.request('/v1/commands',b'{oops',raw=True)[0],400)
        self.assertEqual(self.request('/v1/commands',b'{}',raw=True,headers={'Content-Type':'text/plain'})[0],415)
        self.assertEqual(self.request('/v1/commands',dict(action='query',instrument='fake',command='*IDN?'))[0],403)
        self.assertEqual(self.request('/v1/commands',b'{}',raw=True,headers={'Content-Length':str(MAX_COMMAND_BYTES+1)})[0],413)
    def test_enabled_raw_operations_use_acquisition_owner_and_reject_batches(self):
        self.control.allow_raw=True
        calls=[]
        transport=SimpleNamespace(query=lambda cmd: (calls.append(('query',cmd)) or 'fixture'),
                                  write=lambda cmd: calls.append(('write',cmd)))
        device=SimpleNamespace(id='fake',name='Fake,scope',category='oscilloscope',simulated=False,
                               transport=transport,read=lambda:[Reading('voltage',1.,'V')],close=lambda:None)
        # Add before the worker sees the API operation; all actual I/O is still
        # performed by the worker thread, just as for real drivers.
        self.engine.instruments['fake']=device
        _,accepted=self.request('/v1/commands',dict(action='query',instrument='fake',command='*IDN?'))
        result=self.completed(accepted['id'])
        self.assertEqual(result['result']['response'],'fixture')
        _,accepted=self.request('/v1/commands',dict(action='write',instrument='fake',command='STOP'))
        self.assertEqual(self.completed(accepted['id'])['state'],'succeeded')
        for action,command in (('write','*IDN?'),('query','*IDN?;*RST'),('query','*IDN?\n*RST')):
            _,accepted=self.request('/v1/commands',dict(action=action,instrument='fake',command=command))
            self.assertEqual(self.completed(accepted['id'])['state'],'failed')
        self.assertEqual(calls,[('query','*IDN?'),('write','STOP')])
    def test_physical_profiles_and_scoped_forget_through_http(self):
        from unittest.mock import Mock, patch
        from gate.model import MeasurementFunction
        keys = []
        for index in (1, 2):
            resource = f'tcp://fixture{index}:5025'
            device = SimpleNamespace(id=resource, name=f'FLUKE,45,{index},1.7', device_type='FLUKE:45',
                category='multimeter', simulated=False, close=Mock(), select_function=Mock(),
                functions=lambda:[MeasurementFunction('FREQ', 'Frequency', 'primary.FREQ', 'Hz', True)],
                read=lambda:[Reading('primary.FREQ', 1000, 'Hz')])
            with patch('gate.discovery.connect', return_value=device):
                status, accepted = self.request('/v1/commands', dict(action='connect', resource=resource))
                self.assertEqual(status, 202)
                result = self.completed(accepted['id'])
                self.assertEqual(result['state'], 'succeeded')
                keys.append(result['result']['instrument'])
            self.assertEqual(self.request('/v1/instruments/'+quote(resource, safe=''))[1]['id'], keys[-1])
        _, accepted = self.request('/v1/commands', dict(action='instrument_settings', instrument=keys[0], name='Reference', settings={'function':'FREQ'}))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        _, accepted = self.request('/v1/commands', dict(action='copy_settings', instrument=keys[1], source=keys[0]))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        state = self.request('/v1/state')[1]
        self.assertEqual(state['instrument_profiles'][keys[1]]['settings'], {'function':'FREQ'})
        _, accepted = self.request('/v1/commands', dict(action='forget', instrument=keys[0], resource='tcp://fixture1:5025', scope='connection'))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        self.assertIn(keys[0], self.request('/v1/state')[1]['instrument_profiles'])
        _, accepted = self.request('/v1/commands', dict(action='forget', instrument=keys[0], scope='instrument'))
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        self.assertNotIn(keys[0], self.request('/v1/state')[1]['instrument_profiles'])

    def test_top_bar_measurements_can_be_selected_and_cleared_through_http(self):
        for functions in (['voltage', 'current', 'set_voltage'], []):
            status, accepted = self.request('/v1/commands', dict(action='display_measurements', instrument='demo:power_supply', functions=functions))
            self.assertEqual(status, 202)
            self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
            state = self.request('/v1/state')[1]
            self.assertEqual(state['instrument_profiles']['demo:power_supply']['settings']['display_functions'], functions)
            self.assertFalse(self.engine.instruments['demo:power_supply'].enabled)

    def test_typed_calibrator_source_is_available_without_raw_access(self):
        from unittest.mock import Mock
        configure = Mock()
        device = SimpleNamespace(id='aoip-fixture', name='AOIP,PJ6301,fixture,1',
            category='calibrator', simulated=False, configure_source=configure,
            read=lambda: [Reading('source.voltage', 1.25, 'V')], close=Mock(),
            source_controls={'voltage': {'V6': [-1., 6., .00001]}})
        self.engine.instruments[device.id] = device
        self.assertIn('source', self.request('/v1/health')[1]['actions'])
        status, accepted = self.request('/v1/commands', dict(action='source', instrument=device.id,
            quantity='voltage', value=1.25, range='V6'))
        self.assertEqual(status, 202)
        self.assertEqual(self.completed(accepted['id'])['state'], 'succeeded')
        configure.assert_called_once_with('voltage', 1.25, 'V6')
        self.assertFalse(self.control.allow_raw)

    def test_manifest_is_removed_when_server_stops(self):
        path=self.control.path
        self.control.close()
        self.assertFalse(path.exists())
        # close() remains safe during tearDown.

if __name__=='__main__':
    unittest.main()
