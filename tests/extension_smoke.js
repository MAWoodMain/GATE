// GNOME 50 integration regression: run in a private, headless test Shell.
// gnome-shell-test-tool --headless --disable-animations --extension ZIP THIS_FILE
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as Scripting from 'resource:///org/gnome/shell/ui/scripting.js';

export const METRICS = {};
function check(condition, message) {
    if (!condition) throw new Error(message);
}

let started = false;
export function init() {
    GLib.timeout_add_once(GLib.PRIORITY_DEFAULT, 1500, () => {
        if (!started) Scripting.runPerfScript({run, METRICS}, GLib.getenv('SHELL_PERF_OUTPUT'));
    });
}

export async function run() {
    if (started) return;
    started = true;
    await Scripting.sleep(1000);
    const extension = Main.extensionManager.lookup('gate@mawoodmain.github.io')?.stateObj;
    check(extension?._button, 'GATE failed to enable');
    GLib.source_remove(extension._timer);
    extension._timer = null;
    extension._cancellable.cancel();
    extension._cancellable = null;
    extension._refresh = () => {};

    const snapshot = {
        status: 'Ready', recording: false, updated_utc_ns: Date.now() * 1e6, commands: {},
        instrument_profiles: {
            'demo:multimeter': {settings: {display_functions: []}},
            scope: {settings: {display_functions: ['C1.PKPK']}},
        },
        instruments: [
            {id: 'demo:multimeter', name: 'SIMULATED · Multimeter', category: 'multimeter', simulated: true,
                readings: [{channel: 'voltage_dc', value: 3.3, unit: 'V', quality: 'ok'}]},
            {id: 'scope', resource: '/dev/usbtmc3', name: 'Siglent Technologies,SDS1202X-E,serial,1.3.26',
                category: 'oscilloscope', simulated: false,
                readings: [{channel: 'C1.PKPK', value: 0.08, unit: 'V', quality: 'ok'},
                    {channel: 'C1.FREQ', value: null, unit: 'Hz', quality: 'unavailable'}]},
        ],
    };

    const sentQueue = [];
    let sent;
    extension._sendCommand = (payload, done) => {
        sent = payload;
        sentQueue.push(payload);
        done(null);
    };
    function complete(error = null, payload = sent) {
        check(['display_measurements', 'select_range', 'scan'].includes(payload?.action), 'Wrong control command');
        if (!error && payload.instrument) {
            const settings = snapshot.instrument_profiles[payload.instrument].settings;
            if (payload.action === 'display_measurements') settings.display_functions = [...payload.functions];
            if (payload.ranges) settings.ranges = {...(settings.ranges ?? {}), ...payload.ranges};
            if (payload.action === 'select_range') settings.ranges = {...(settings.ranges ?? {}), [payload.control]: payload.range};
        }
        snapshot.commands[payload.request] = error ? {state: 'failed', error} : {state: 'succeeded'};
        extension._render(snapshot);
    }

    extension._render(snapshot);

    // Output-capable PSU card has launcher & discrete ON/OFF formatting.
    snapshot.instruments.push({
        id: 'psu', name: 'Fixture PSU', category: 'power_supply', simulated: true,
        output_control_supported: true,
        readings: [
            {channel: 'voltage', value: 5.0, unit: 'V', quality: 'ok'},
            {channel: 'current', value: 0.42, unit: 'A', quality: 'ok'},
            {channel: 'output_enabled', value: 1, unit: '', quality: 'ok'},
        ],
    });
    extension._render(snapshot);
    const psu = extension._devices.get('psu');
    const outputItem = psu.outputItem;
    check(outputItem?.sensitive, 'Output-capable instrument has no output launcher');
    check(psu.item._preview.text.includes('5.0000 V') && psu.item._preview.text.includes('420.00 mA') && psu.item._preview.text.includes('ON'),
        `PSU header preview missing live V/A/ON: ${psu.item._preview.text}`);
    extension._render(snapshot);
    check(extension._devices.get('psu').outputItem === outputItem, 'Refresh replaced output launcher');
    snapshot.instruments.pop();
    extension._render(snapshot);

    const selector = extension._deviceSection;
    const scope = extension._devices.get('scope');
    const meter = extension._devices.get('demo:multimeter');
    const voltage = scope.functions.get('C1.PKPK').item;
    const frequency = scope.functions.get('C1.FREQ').item;
    check(scope.item !== meter.item, 'Devices must have separate cards');
    check(extension._liveSection.firstMenuItem === scope.section, 'Real hardware should precede demos');
    check(voltage.state && !frequency.state, 'Saved checkbox selection did not load');

    // Expanding instrument shows its functions directly without a deep submenu maze.
    extension._button.menu.open(false);
    scope.setExpanded(true);
    check(scope.channels.size === 1 && scope.channels.has('C1'), 'Scope inputs are not tracked by channel');
    const scopeChannel = scope.channels.get('C1');
    check(scope.isExpanded() && scope.body.actor.visible, 'Instrument did not expand');
    check(!scopeChannel.item.visible, 'Single-channel instrument should not show redundant channel header');

    voltage.grab_key_focus();
    await Scripting.sleep(250);
    for (let index = 0; index < 3; index++) {
        snapshot.instruments[1].readings[0].value += 0.001;
        extension._render(snapshot);
        await Scripting.sleep(150);
        check(extension._deviceSection === selector, 'Refresh replaced device section');
        check(extension._devices.get('scope') === scope, 'Refresh replaced device card');
        check(scope.functions.get('C1.PKPK').item === voltage, 'Refresh replaced measurement row');
        check(extension._button.menu.isOpen && scope.isExpanded() && scope.body.actor.visible, 'Refresh closed expanded instrument');
        check(global.stage.get_key_focus() === voltage, 'Refresh lost keyboard focus');
    }
    check(voltage._value.text.includes('83.000 mV'), `Live SI value did not update: ${voltage._value.text}`);

    // Direct 1-click toggle keeps menu open and preserves existing selections.
    frequency.activate(null);
    check(sent.functions.includes('C1.PKPK') && sent.functions.includes('C1.FREQ'), 'Second channel replaced the first');
    check(extension._button.menu.isOpen && scope.isExpanded(), 'Toggling closed the measurement menu');
    complete();
    check(voltage.state && frequency.state, 'Multiple switches cannot stay checked');
    check(extension._panelText.includes('83.000 mV') && extension._panelText.includes('unavailable'),
        `Multiple scope readings are not shown: ${extension._panelText}`);

    snapshot.instruments[1].readings[1] = {channel: 'C1.FREQ', value: 1000, unit: 'Hz', quality: 'ok'};
    extension._render(snapshot);
    check(scope.functions.get('C1.FREQ').item === frequency, 'Quality change replaced measurement row');
    check(extension._panelText.includes('1.0000 kHz'), `Selected channel did not recover: ${extension._panelText}`);

    // Channel-wide range control without Auto preserves instrument setting until chosen.
    snapshot.instruments[1].range_controls = [{
        id: 'C1.scale', label: 'Input scale', instrument_channel: 'C1',
        options: [{id: '0.1', label: '100 mV/div'}, {id: '1', label: '1 V/div'}],
    }];
    extension._render(snapshot);
    const sharedRange = scopeChannel.rangeMenus.get('C1.scale');
    check(sharedRange && !sharedRange.options.get('0.1').state && sharedRange.item._pill.text.includes('Instrument setting'),
        'Channel-wide range without Auto does not preserve the instrument setting');
    sharedRange.setOpen(true);
    extension._render(snapshot);
    check(sharedRange.trayItem.visible, 'Channel-wide range tray did not open');
    sharedRange.options.get('0.1').activate(null);
    complete();
    check(sharedRange.options.get('0.1').state && voltage.state && frequency.state,
        'Channel-wide range changed the function selections');
    check(sharedRange.isOpen() && sharedRange.trayItem.visible, 'Channel-wide range closed after selection');

    // Cross-instrument selections coexist and unchecking hides only the unchecked item.
    meter.functions.get('voltage_dc').item.activate(null);
    complete();
    check(extension._panelText.includes('3.3000 V') && extension._panelText.includes('1.0000 kHz'),
        `Selections from different instruments do not coexist: ${extension._panelText}`);

    voltage.activate(null);
    complete();
    check(!voltage.state && frequency.state && !extension._panelText.includes('83.000 mV'), 'Unchecking one channel hides other channels');

    frequency.activate(null);
    complete();
    check(!extension._panelText.includes('SDS1202X-E') && extension._panelText.includes('3.3000 V'),
        'Hiding an instrument hides unrelated measurements');

    meter.functions.get('voltage_dc').item.activate(null);
    complete();
    check(extension._panelText === 'GATE' && extension._panelChips.size === 0,
        `No selection should leave a compact GATE indicator: ${extension._panelText}`);
    extension._render(snapshot);
    check(extension._panelText === 'GATE', 'Refresh auto-selected a hidden reading');

    // No arbitrary channel-count cap, including readings from the same device.
    for (let index = 0; index < 12; index++)
        snapshot.instruments[1].readings.push({channel: `extra${index}`, value: index, unit: 'V', quality: 'ok'});
    extension._render(snapshot);
    for (const row of scope.functions.values()) {
        row.item.activate(null);
        complete();
    }
    check(snapshot.instrument_profiles.scope.settings.display_functions.length === 14, 'Channel selection has an arbitrary limit');
    check(extension._panelText.includes('extra11'), 'Last selected channel is absent');

    // Clear all top-bar readings footer button works cleanly.
    check(extension._clearBtn.visible, 'Hide all button should be visible when readings are pinned');

    // Service offline & recovery.
    extension._offline();
    check(scope.functions.get('C1.FREQ').item._value.text.includes('offline') && !frequency.sensitive, 'Offline readings look live');
    check(extension._label.text === 'GATE · offline', 'Offline panel label missing');
    extension._render(snapshot);
    check(frequency.sensitive && frequency.state, 'Recovery lost the selections');

    // Unrelated disconnect does not collapse an open instrument card.
    extension._button.menu.open(false);
    scope.setExpanded(true);
    snapshot.instruments = snapshot.instruments.filter(device => !device.simulated);
    extension._render(snapshot);
    check(extension._devices.size === 1 && scope.isExpanded(), 'Unrelated disconnect rebuilt or closed the scope card');

    // Mutually exclusive DMM functions replace one another, with Auto default & rollback.
    const fluke = {
        id: 'fluke', resource: 'serial:///dev/fixture', name: 'FLUKE,45,fixture,1.7',
        simulated: false, category: 'multimeter', current_function: 'VDC',
        readings: [{channel: 'primary.VDC', value: 0.17, unit: 'V', quality: 'ok'}],
        functions: [
            {id: 'VDC', channel: 'primary.VDC', label: 'DC voltage', unit: 'V', configurable: true, exclusive_group: 'primary'},
            {id: 'OHMS', channel: 'primary.OHMS', label: 'Resistance', unit: 'Ω', configurable: true, exclusive_group: 'primary'},
        ],
        range_controls: ['VDC', 'OHMS'].map(id => ({
            id, function: id, instrument_channel: 'primary',
            label: id, options: [
                {id: 'auto', label: 'Autorange', automatic: true},
                {id: '1', label: 'Range 1'},
                {id: '2', label: 'Range 2'},
            ],
        })),
    };
    snapshot.instruments.push(fluke);
    snapshot.instrument_profiles.fluke = {settings: {display_functions: ['VDC']}};
    extension._render(snapshot);

    const meterDevice = extension._devices.get('fluke');
    const voltageRange = meterDevice.functions.get('VDC').rangeMenus.get('VDC');
    meterDevice.setExpanded(true);
    voltageRange.setOpen(true);
    extension._render(snapshot);
    check(meterDevice.isExpanded() && voltageRange.trayItem.visible, 'Inline range tray did not open');
    check(voltageRange.options.get('auto').state && meterDevice.functions.get('VDC').item._rangeBtnLabel.text.includes('Auto'),
        'Auto is not the default range');
    check(!meterDevice.functions.get('OHMS').rangeMenus.get('OHMS').options.get('1').sensitive,
        'Inactive function range is enabled');

    voltageRange.options.get('2').activate(null);
    check(sent.action === 'select_range' && sent.control === 'VDC' && sent.range === '2', 'Manual range command is wrong');
    check(voltageRange.options.get('auto').state && !voltageRange.options.get('2').state,
        'Range changed before hardware confirmation');
    complete();
    check(voltageRange.options.get('2').state && !voltageRange.options.get('auto').state, 'Confirmed range did not load');
    check(voltageRange.trayItem.visible && meterDevice.isExpanded(), 'Range selection closed the inline tray');

    voltageRange.options.get('1').activate(null);
    complete('Meter refused range');
    check(voltageRange.options.get('2').state && extension._bannerItem.visible &&
        extension._bannerLabel.text.includes('Meter refused range'),
        'Failed range did not roll back or show error banner');
    check(extension._bannerDismiss.visible, 'Error banner dismiss button missing');
    extension._bannerDismiss.emit('clicked', 1);
    check(!extension._bannerItem.visible, 'Error banner did not dismiss');

    const ohms = meterDevice.functions.get('OHMS').item;
    check(ohms._value.text.includes('inactive'), 'Inactive resistance mode is missing');
    check(meterDevice.functions.size === 2, 'Unexpected secondary-display controls');
    ohms.activate(null);
    check(sent.ranges?.OHMS === 'auto', 'Enabling an unset function does not apply Auto');
    check(sent.functions.length === 1 && sent.functions[0] === 'OHMS', 'Mutually exclusive functions were combined');
    check(extension._panelText.includes('DCV') && !extension._panelText.includes('Ω'), 'Panel changed before hardware confirmed');
    check(ohms._value.text.includes('switching'), 'Pending change is not indicated');
    fluke.current_function = 'OHMS';
    fluke.readings = [{channel: 'primary.OHMS', value: 1000, unit: 'Ω', quality: 'ok'}];
    complete();
    check(ohms.state && !meterDevice.functions.get('VDC').item.state, 'Confirmed mode did not replace the old switch');
    check(extension._panelText.includes('1.0000 kΩ') && extension._panelText.includes('extra11'),
        `Switching a DMM replaced other instruments: ${extension._panelText}`);

    meterDevice.functions.get('VDC').item.activate(null);
    check(!sent.ranges?.VDC, 'Showing a function overwrote its saved manual range with Auto');
    complete('Meter refused voltage mode');
    check(ohms.state && extension._panelText.includes('1.0000 kΩ'), 'Failed switch changed displayed function');
    check(extension._bannerItem.visible && extension._bannerLabel.text.includes('Meter refused'), 'Failed switch error is hidden');

    // Transport handover preserves actor identity and state.
    fluke.resource = 'tcp://meter:5025';
    extension._render(snapshot);
    check(extension._devices.get('fluke') === meterDevice && ohms.state, 'Connection handover lost stable selections');

    ohms.activate(null);
    complete();
    check(!extension._panelText.includes('FLUKE') && extension._panelText.includes('extra11'), 'DMM cannot hide all readings');

    // Offline instruments move into the collapsible offline drawer with pinned badge and stay configurable.
    snapshot.instrument_profiles.fluke = {
        identity: fluke.name, name: '', serial: 'fixture',
        category: 'multimeter', functions: fluke.functions, range_controls: fluke.range_controls,
        settings: {display_functions: ['OHMS'], function: 'OHMS'},
    };
    snapshot.instruments = snapshot.instruments.filter(item => item.id !== 'fluke');
    extension._render(snapshot);
    check(extension._panelText.includes('offline'), 'Selected disconnected instrument disappeared silently');
    check(extension._offlineHeader.visible && extension._offlineBadge.visible && extension._offlineBadge.text.includes('1 pinned'),
        'Offline section header did not show pinned count badge');
    check(extension._devices.get('fluke').functions.get('OHMS').item.state, 'Missing instrument lost its switch');
    check(!extension._devices.get('fluke').functions.get('OHMS').rangeMenus.get('OHMS').options.get('auto').sensitive,
        'Disconnected instrument range is enabled');
    extension._devices.get('fluke').functions.get('OHMS').item.activate(null);
    complete();
    check(!extension._panelText.includes('FLUKE'), 'A missing instrument cannot be hidden');
    check(!extension._offlineBadge.visible, 'Offline pinned badge stayed visible after unpinning');

    // Multi-channel SMU keeps channels independent and shows channel headers.
    const smu = {
        id: 'smu', name: 'Fixture,SMU,serial,1', simulated: true, category: 'smu',
        current_functions: {source: 'source.voltage', measure: 'measure.resistance'},
        readings: [
            {channel: 'source.value', value: 1, unit: 'V', quality: 'ok'},
            {channel: 'measure.value', value: 100, unit: 'Ω', quality: 'ok'},
        ],
        functions: [
            {id: 'source.voltage', instrument_channel: 'source', channel: 'source.value', label: 'Source voltage', unit: 'V', configurable: true, exclusive_group: 'mode'},
            {id: 'source.current', instrument_channel: 'source', channel: 'source.value', label: 'Source current', unit: 'A', configurable: true, exclusive_group: 'mode'},
            {id: 'measure.resistance', instrument_channel: 'measure', channel: 'measure.value', label: 'Resistance', unit: 'Ω', configurable: true, exclusive_group: 'mode'},
            {id: 'measure.voltage', instrument_channel: 'measure', channel: 'measure.value', label: 'Measured voltage', unit: 'V', configurable: true, exclusive_group: 'mode'},
            {id: 'measure.current', instrument_channel: 'measure', channel: 'measure.value', label: 'Measured current', unit: 'A', configurable: true, exclusive_group: 'mode'},
        ],
    };
    snapshot.instruments.push(smu);
    snapshot.instrument_profiles.smu = {settings: {display_functions: ['source.voltage', 'measure.resistance']}};
    extension._render(snapshot);
    const smuDevice = extension._devices.get('smu');
    check(smuDevice.channels.size === 2 && smuDevice.channels.has('source') && smuDevice.channels.has('measure'),
        'SMU source and measurement are not separate channels');
    check(smuDevice.channels.get('source').item.visible && smuDevice.channels.get('measure').item.visible,
        'Multi-channel instrument did not display channel headers');
    check(smuDevice.functions.size === 5, 'Functions sharing reading keys collapsed into one row');

    smuDevice.functions.get('source.current').item.activate(null);
    check(sent.functions.includes('source.current') && sent.functions.includes('measure.resistance') &&
        !sent.functions.includes('source.voltage'), 'Source selection replaced the measurement channel');
    complete();

    smuDevice.functions.get('measure.voltage').item.activate(null);
    check(sent.functions.includes('source.current') && sent.functions.includes('measure.voltage') &&
        !sent.functions.includes('measure.resistance'), 'Measurement selection replaced the source channel');
    complete();

    // Experiment running locks controls and shows info banner.
    snapshot.experiment_run = {state: 'running'};
    extension._render(snapshot);
    check(!smuDevice.functions.get('source.current').item.sensitive, 'Controls stayed enabled during active experiment');
    check(!extension._scanBtn.reactive, 'Scan button stayed enabled during active experiment');
    check(extension._bannerItem.visible && extension._bannerLabel.text.includes('Experiment running'),
        'Active experiment banner missing');
    snapshot.experiment_run = null;
    extension._render(snapshot);

    // Rescan button triggers scan action.
    extension._scanBtn.emit('clicked', 1);
    check(sent.action === 'scan', 'Scan button did not send scan command');
    complete();
    check(!extension._scanning, 'Scanning state did not clear on confirmation');

    scope.setExpanded(false);
    extension._button.menu.close(false);
    await Scripting.sleep(300);
    extension._quitBtn.emit('clicked', 1);
    await Scripting.sleep(300);
    check(extension._quitDialog, 'Quit confirmation did not open');
    extension._quitDialog.close();
    await Scripting.sleep(300);
    check(extension._button.visible, 'Cancel hid the widget');
    extension._suspendWidget();
    check(!extension._button.visible && !extension._timer, 'Widget kept polling after quit');
    extension._resumeWidget();
    check(extension._button.visible && extension._timer, 'Widget did not resume');
    print('PASS: redesigned top bar pills, flattened instrument cards, 1-click toggles, inline range chips, offline drawer, focus preservation, confirmation rollback, independent channels, experiment lock and scan');
}
