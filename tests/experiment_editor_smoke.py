"""Run under a private dbus-run-session with a GTK display."""
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate.service import proxy, call

process = subprocess.Popen([sys.executable, '-m', 'gate', 'service', '--demo', '--ephemeral', '--no-control-api'])
try:
    for _ in range(60):
        try:
            if call(proxy(), 'Snapshot')['instruments']:
                break
        except Exception:
            pass
        time.sleep(.1)
    else:
        raise AssertionError('Service did not start')
    from gate.app import Window
    from gi.repository import Gtk, GLib
    app = Gtk.Application(application_id='io.github.MAWoodMain.GATE.EditorSmoke')
    app.register(None)
    window = Window(app)
    window.present()
    loop = GLib.MainLoop()
    errors, dialogs = [], []
    attempts = 0
    editor = None

    def begin():
        global editor
        try:
            assert window.online
            editor = window.new_experiment()
            dialogs.append(editor)
            editor.response(Gtk.ResponseType.ACCEPT)
            assert editor.error.get_visible() and not editor.saving
            # The four signed labels from a blank draft must survive wiring,
            # review and serialization, including signed equipment pins.
            editor.name.set_text('Test')
            editor.description.set_text('Check terminal polarity')
            editor.dut_name.set_text('xxx')
            editor.dut_terminals.set_text('IN_+,IN_-,OUT_+,OUT_-')
            editor.add_preset('supply')
            editor.add_preset('load')
            editor.roles[0]['terminals'].set_text('+,−')
            editor.tabs.set_current_page(2)
            for label, pin, role, polarity in [
                    ('IN_+', 'in_positive', 'supply', 'positive'),
                    ('IN_-', 'in_negative', 'supply', 'negative'),
                    ('OUT_+', 'out_positive', 'load', 'positive'),
                    ('OUT_-', 'out_negative', 'load', 'negative')]:
                assert editor.board.pin_labels['dut.' + pin] == 'xxx · ' + label
                editor.board.ports['dut.' + pin].emit('clicked')
                editor.board.ports[role + '.' + polarity].emit('clicked')
            editor.tabs.set_current_page(4)
            assert editor.save_button.get_sensitive()
            signed = editor.definition()
            assert signed['dut']['terminals'] == ['in_positive', 'in_negative', 'out_positive', 'out_negative']
            assert signed['connections'] == [['dut.' + pin, role + '.' + polarity]
                for pin, role, polarity in [('in_positive', 'supply', 'positive'), ('in_negative', 'supply', 'negative'),
                                             ('out_positive', 'load', 'positive'), ('out_negative', 'load', 'negative')]]
            editor.tabs.set_current_page(0)
            editor.dut_terminals.set_text('IN_+, IN positive')
            editor.tabs.set_current_page(2)
            assert not editor.board and not editor.add_picker.get_sensitive()
            warning = editor.diagram.get_first_child()
            assert 'IN_+' in warning.get_first_child().get_next_sibling().get_text()
            warning.get_last_child().emit('clicked')
            assert editor.tabs.get_current_page() == 0
            editor.dut_terminals.set_text('IN_+,IN_-,OUT_+,OUT_-')
            editor.tabs.set_current_page(2)
            assert editor.add_picker.get_sensitive() and editor.definition() == signed
            editor.tabs.set_current_page(0)
            editor.load_example('blank')
            # Starter cards build real, service-compatible definitions.
            editor.starters['capture'].emit('clicked')
            assert len(editor.definition()['connections']) == 2
            editor.tabs.set_current_page(2)
            assert len(editor.board.pairs) == 2
            editor.wires[0]['remove'].emit('clicked')
            assert len(editor.board.pairs) == 1
            editor.tabs.set_current_page(4)
            assert not editor.save_button.get_sensitive()
            editor.review_content.get_first_child().get_last_child().emit('clicked')
            assert editor.tabs.get_current_page() == 2
            first = editor.board.ports['meter.positive']
            second = editor.board.ports['dut.signal']
            first.emit('clicked')
            first.emit('clicked')
            assert not editor.board.anchor
            first.emit('clicked')
            second.emit('clicked')
            assert len(editor.wires) == 2 and len(editor.board.pairs) == 2
            second.emit('clicked')
            first.emit('clicked')
            assert len(editor.wires) == 2, 'Reverse duplicate connection added'
            editor.wires[1]['to'].set_active_id('dut.ground')
            assert editor.board.pairs[1][1] == 'dut.ground'
            editor.wires[1]['to'].set_active_id('dut.signal')
            editor.tabs.set_current_page(3)
            editor.template_buttons['efficiency'].emit('clicked')
            assert editor.error.get_visible() and len(editor.tests) == 1
            editor.template_buttons['capture'].emit('clicked')
            assert len(editor.tests) == 2 and len(editor.definition()['tests']) == 2
            capture = editor.tests[0]
            for _ in range(2):
                dialog = editor.open_builder(capture)
                dialogs.append(dialog)
                dialog.response(Gtk.ResponseType.CLOSE)
                assert not capture['builder'].get_parent()
            editor.tabs.set_current_page(4)
            assert editor.save_button.get_sensitive() and editor.save_button.get_visible()
            editor.load_example('blank')
            editor.tabs.set_current_page(1)
            editor.presets['supply'].emit('clicked')
            editor.presets['supply'].emit('clicked')
            assert [r['key'].get_text() for r in editor.roles] == ['supply', 'supply_2']
            editor.load_example('blank')
            editor.tabs.set_current_page(0)
            editor.name.set_text('Simple supply test')
            editor.description.set_text('Exercise a supply and DUT')
            editor.dut_name.set_text('DUT')
            editor.dut_terminals.set_text('Input positive, Input negative')
            role = editor.roles[0]
            role['name'].set_text('Supply')
            role['terminals'].set_text('Positive, Negative')
            role['checks']['source.dc_voltage'].set_active(True)
            test = editor.tests[0]
            test['name'].set_text('Voltage sweep')
            test['description'].get_buffer().set_text('Vary the supply and measure DUT behaviour.')
            editor.add_wire([role['id'] + '.positive', 'dut.input_positive'])
            editor.add_wire([role['id'] + '.negative', 'dut.input_negative'])
            assert len(editor.definition()['connections']) == 2
            editor.load_example()
            editor.tests[0]['specification'].get_buffer().set_text('{invalid JSON')
            editor.response(Gtk.ResponseType.ACCEPT)
            assert editor.error.get_visible() and not editor.saving
            editor.load_example()
            definition = editor.definition()
            assert definition['tests']['efficiency']['schema_version'] == 1
            assert len(definition['connections']) == 4
            assert {key for key, role in definition['roles'].items() if not role.get('optional', False)} == {'supply', 'load'}
            assert definition['roles']['thermal']['optional'] and not definition['roles']['thermal']['terminals']
            assert len(definition['tests']) == 2
            # Role and terminal edits invalidate old wiring instead of retargeting it.
            editor.dut_terminals.set_text('Different terminal')
            try:
                editor.definition()
            except ValueError:
                pass
            else:
                raise AssertionError('Stale wiring must be rejected')
            editor.load_example()
            editor.name.set_text('Created in desktop smoke test')
            builder = editor.tests[0]['builder']
            builder.forms['Testing'].children['label'][1].entry.set_text('Efficiency built in GUI')
            extra = editor.add_role()
            extra['remove'].emit('clicked')
            extra = editor.add_test('Temporary', 'Temporary procedure')
            extra['remove'].emit('clicked')
            wire = editor.add_wire()
            wire['remove'].emit('clicked')
            window.online = False
            editor.response(Gtk.ResponseType.ACCEPT)
            assert 'background service' in editor.error.get_text()
            window.online = True
            window.experiments_supported = False
            editor.response(Gtk.ResponseType.ACCEPT)
            assert not editor.saving and 'Restart' in editor.error.get_text()
            window.experiments_supported = True
            # Service failures retain the completed form and allow retry.
            command = window.command
            window.command = Mock(side_effect=lambda *args, **kwargs: kwargs['on_complete'](
                dict(state='failed', error='Fixture save failure')))
            editor.response(Gtk.ResponseType.ACCEPT)
            assert editor.get_visible() and not editor.saving
            assert editor.error.get_text() == 'Fixture save failure'
            assert editor.save_button.get_sensitive()
            window.command = command
            editor.tabs.set_current_page(4)
            assert editor.save_button.get_sensitive()
            editor.save_button.emit('clicked')
            assert editor.saving
            GLib.timeout_add(100, saved)
        except Exception as exc:
            errors.append(exc)
            window.close()
            loop.quit()
        return False

    def saved():
        global attempts
        attempts += 1
        try:
            if editor.saving:
                assert attempts < 60, 'Experiment creation timed out'
                return True
            assert not editor.get_visible(), editor.error.get_text()
            assert window.pages.get_visible_child_name() == 'experiment:' + editor.identity
            definition = call(proxy(), 'Snapshot')['experiments'][editor.identity]
            assert definition['name'] == 'Created in desktop smoke test'
            assert len(definition['connections']) == 4
            assert {key for key, role in definition['roles'].items() if not role.get('optional', False)} == {'supply', 'load'}
            assert definition['roles']['thermal']['optional'] and not definition['roles']['thermal']['terminals']
            assert len(definition['tests']) == 2
            assert definition['tests']['efficiency']['label'] == 'Efficiency built in GUI'
            # Editing an existing experiment preserves its ID and pre-populates its blueprint.
            edit_dlg = window.edit_experiment(definition)
            dialogs.append(edit_dlg)
            assert edit_dlg.identity == definition['id'] and edit_dlg.editing
            assert edit_dlg.name.get_text() == 'Created in desktop smoke test'
            assert len(edit_dlg.wires) == 4 and len(edit_dlg.tests) == 2
            edit_dlg.clear_wires()
            assert len(edit_dlg.wires) == 0
            edit_dlg.auto_wire()
            assert len(edit_dlg.wires) == 4
            edit_dlg.response(Gtk.ResponseType.CANCEL)
            cancelled = window.new_experiment()
            dialogs.append(cancelled)
            cancelled.response(Gtk.ResponseType.CANCEL)
            assert cancelled.identity not in call(proxy(), 'Snapshot')['experiments']
            print('PASS: experiment editor validation, wiring changes, auto-wire, edit existing, add/remove, failure retry, live save and navigation, cancel')
        except Exception as exc:
            errors.append(exc)
        window.close()
        loop.quit()
        return False

    GLib.timeout_add(1000, begin)
    loop.run()
    if errors:
        raise errors[0]
finally:
    process.terminate()
    process.wait(timeout=10)
