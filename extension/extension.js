import Atk from 'gi://Atk';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as ModalDialog from 'resource:///org/gnome/shell/ui/modalDialog.js';
import * as Dialog from 'resource:///org/gnome/shell/ui/dialog.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const BUS = 'io.github.MAWoodMain.GATE';
const PATH = '/io/github/MAWoodMain/GATE';

const SI_UNITS = new Set(['V', 'A', 'W', 'Ω', 'Hz', 'F', 's']);
const SI_PREFIXES = {
    '-12': 'p', '-9': 'n', '-6': 'µ', '-3': 'm',
    0: '', 3: 'k', 6: 'M', 9: 'G',
};

const CATEGORY_BADGES = {
    multimeter: 'DMM',
    power_supply: 'PSU',
    oscilloscope: 'OSC',
    calibrator: 'CAL',
    smu: 'SMU',
    thermometer: 'TEMP',
};

const SHORT_LABELS = {
    VDC: 'DCV', VAC: 'ACV', VACDC: 'AC+DC V',
    ADC: 'DCI', AAC: 'ACI', AACDC: 'AC+DC I',
    OHMS: 'Ω', OHMS4: '4W Ω',
    PKPK: 'Vpp', RMS: 'Vrms', FREQ: 'Freq', PER: 'Per',
    CAP: 'Cap', DIODE: 'Diode', CONT: 'Cont',
    TEMPC: 'Temp', TEMPF: 'Temp',
    voltage_dc: 'DCV', voltage_ac: 'ACV', current_dc: 'DCI', current_ac: 'ACI',
    resistance: 'Ω', resistance_4wire: '4W Ω', frequency: 'Freq', period: 'Per',
    capacitance: 'Cap', diode: 'Diode', continuity: 'Cont', temperature: 'Temp',
    voltage: 'V', current: 'I', power: 'P',
    set_voltage: 'Vset', current_limit: 'Ilim', output_enabled: 'Out',
    regulation: 'Reg', protection: 'Prot',
};

function makeVBox(params = {}) {
    const box = new St.BoxLayout(params);
    if ('orientation' in box)
        box.orientation = Clutter.Orientation.VERTICAL;
    else
        box.vertical = true;
    return box;
}

function makeWrappedLabel(text, styleClass) {
    const label = new St.Label({text, style_class: styleClass, x_expand: true});
    label.clutter_text.line_wrap = true;
    label.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
    label.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    return label;
}

function makeEllipsizedLabel(text, styleClass, extra = {}) {
    const label = new St.Label({
        text,
        style_class: styleClass,
        y_align: Clutter.ActorAlign.CENTER,
        ...extra,
    });
    label.clutter_text.ellipsize = Pango.EllipsizeMode.END;
    return label;
}

function deviceName(instrument) {
    if (instrument.custom_name) return instrument.custom_name;
    if (instrument.simulated) {
        const category = {
            multimeter: 'Multimeter',
            power_supply: 'Power supply',
            oscilloscope: 'Oscilloscope',
            calibrator: 'Calibrator',
            smu: 'SMU',
            thermometer: 'Thermometer',
        }[instrument.category] ?? instrument.category;
        return `DEMO · ${category}`;
    }
    const fields = instrument.name.split(',').map(field => field.trim());
    return fields.slice(0, 2).join(' ').replace(/ Technologies/i, '');
}

function channelName(channel) {
    const names = {
        PKPK: 'Peak-to-peak', RMS: 'RMS voltage', FREQ: 'Frequency',
        voltage_dc: 'DC voltage', set_voltage: 'Voltage setpoint',
        output_enabled: 'Output enabled', voltage: 'Voltage', current: 'Current',
        VDC: 'DC voltage', VAC: 'AC voltage', VACDC: 'AC + DC voltage',
        ADC: 'DC current', AAC: 'AC current', AACDC: 'AC + DC current',
        OHMS: 'Resistance', DIODE: 'Diode voltage', CONT: 'Continuity voltage',
        power: 'Power', decibels: 'Decibels', disabled: 'Display off',
    };
    const parts = channel.split('.');
    const display = {primary: 'Primary', secondary: 'Secondary'}[parts[0]] ?? parts[0];
    return parts.length >= 2
        ? `${display} · ${names[parts[1]] ?? parts[1]}${parts.length > 2 ? ` (${parts.slice(2).join('.')})` : ''}`
        : names[channel] ?? channel;
}

function panelDeviceName(instrument) {
    if (instrument.custom_name) return instrument.custom_name;
    if (instrument.simulated) {
        const badge = categoryBadge(instrument.category);
        return `DEMO ${badge}`;
    }
    const fields = instrument.name.split(',').map(field => field.trim());
    if (fields.length >= 2 && fields[1]) {
        const model = fields[1];
        // Purely numeric or generic models (e.g. "45", "365 series") need the maker prefix.
        if (/^\d/.test(model) && !/[A-Za-z]{2,}/.test(model.replace(/series/i, ''))) {
            const make = fields[0].replace(/ Technologies/i, '').split(/\s+/)[0];
            return `${make} ${model.replace(/\s+series$/i, '')}`;
        }
        return model;
    }
    return deviceName(instrument);
}

function stripChannelPrefix(label, channelId, channelLabel) {
    for (const prefix of [channelId, channelLabel]) {
        if (!prefix) continue;
        const sep = `${prefix} · `;
        if (label.startsWith(sep)) return label.slice(sep.length);
        const space = `${prefix} `;
        if (label.startsWith(space)) {
            const rest = label.slice(space.length);
            return rest ? rest[0].toUpperCase() + rest.slice(1) : rest;
        }
    }
    return label;
}

const SELF_DESCRIBING_KEYS = new Set(['voltage', 'current', 'power', 'output_enabled', 'regulation', 'protection']);

function shortFunctionLabel(fn, multiChannel) {
    const baseKey = fn.id.includes('.') ? fn.id.split('.').slice(1).join('.') : fn.id;
    const ch = fn.instrument_channel;
    if (!multiChannel && SELF_DESCRIBING_KEYS.has(baseKey))
        return '';
    const short = SHORT_LABELS[fn.id] ?? SHORT_LABELS[baseKey] ?? SHORT_LABELS[fn.channel];
    if (short) {
        if (multiChannel && ch && ch !== 'primary') {
            if (SELF_DESCRIBING_KEYS.has(baseKey)) return ch;
            return `${ch} ${short}`;
        }
        return short;
    }
    return fn.label === fn.channel ? channelName(fn.channel) : fn.label;
}

function discreteReadingText(reading) {
    if (reading.unit) return null;
    const key = reading.channel.split('.').at(-1);
    const val = Number(reading.value);
    if (key === 'output_enabled' || key === 'enabled') {
        if (val === 1) return {text: 'ON', tone: 'on'};
        if (val === 0) return {text: 'OFF', tone: 'muted'};
    }
    if (key === 'regulation') {
        if (val === 0) return {text: 'CV', tone: 'normal'};
        if (val === 1) return {text: 'CC', tone: 'warn'};
    }
    if (key === 'protection') {
        if (val === 0) return {text: 'OK', tone: 'on'};
        if (val === 1) return {text: 'OVP', tone: 'warn'};
        if (val === 2) return {text: 'OCP', tone: 'warn'};
    }
    return null;
}

function formatReading(reading) {
    if (reading.value === null || reading.quality !== 'ok') {
        if (reading.quality === 'overload')
            return {text: 'OL (overload)', tone: 'warn'};
        return {
            text: `— (${reading.quality})`,
            tone: reading.quality === 'error' ? 'warn' : 'muted',
        };
    }
    const discrete = discreteReadingText(reading);
    if (discrete) return discrete;

    const num = Number(reading.value);
    const unit = reading.unit ?? '';
    if (!Number.isFinite(num)) return {text: `— (${reading.quality})`, tone: 'warn'};

    if (SI_UNITS.has(unit)) {
        if (num === 0) return {text: `0.0000 ${unit}`, tone: 'normal'};
        let exp = Math.floor(Math.log10(Math.abs(num)) / 3) * 3;
        exp = Math.max(-12, Math.min(9, exp));
        let scaled = num / (10 ** exp);
        if (Math.abs(Number(scaled.toPrecision(5))) >= 1000 && exp < 9) {
            exp += 3;
            scaled /= 1000;
        }
        const abs = Math.abs(scaled);
        const decimals = abs >= 100 ? 2 : abs >= 10 ? 3 : 4;
        const prefix = SI_PREFIXES[exp] ?? '';
        return {text: `${scaled.toFixed(decimals)} ${prefix}${unit}`, tone: 'normal'};
    }
    return {text: `${num.toPrecision(5)} ${unit}`.trim(), tone: 'normal'};
}

function functionGroup(fn) {
    const group = fn.exclusive_group ?? (fn.configurable ? 'primary' : null);
    return group === null ? null : JSON.stringify([fn.instrument_channel ?? 'primary', group]);
}

function categoryBadge(category) {
    return CATEGORY_BADGES[category] ?? (category ? category.slice(0, 4).toUpperCase() : 'INST');
}

// Clickable menu item that never closes the popup menu on click/Space/Enter.
const StickyMenuItem = GObject.registerClass({
    Signals: {'sticky-activate': {}},
}, class StickyMenuItem extends PopupMenu.PopupBaseMenuItem {
    activate(_event) {
        if (this.sensitive) this.emit('sticky-activate');
    }
});

// Expandable header row for an instrument card with category badge & live preview.
const InstrumentHeaderItem = GObject.registerClass(class InstrumentHeaderItem extends StickyMenuItem {
    _init() {
        super._init({style_class: 'gate-device-header'});
        const row = new St.BoxLayout({style_class: 'gate-device-row', x_expand: true});
        this._chevron = new St.Icon({
            icon_name: 'pan-end-symbolic',
            icon_size: 14,
            style_class: 'gate-chevron',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._badge = new St.Label({
            text: 'INST',
            style_class: 'gate-cat-badge',
            y_align: Clutter.ActorAlign.CENTER,
        });
        const textCol = makeVBox({style_class: 'gate-device-text', x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        this._title = makeEllipsizedLabel('', 'gate-device-title', {x_expand: true});
        this._subtitle = makeEllipsizedLabel('', 'gate-device-sub', {x_expand: true, visible: false});
        textCol.add_child(this._title);
        textCol.add_child(this._subtitle);
        this._preview = new St.Label({
            text: '',
            style_class: 'gate-device-preview',
            y_align: Clutter.ActorAlign.CENTER,
        });
        row.add_child(this._chevron);
        row.add_child(this._badge);
        row.add_child(textCol);
        row.add_child(this._preview);
        this.add_child(row);
        this._expanded = false;
        this._catClass = null;
    }

    get label() {
        return this._title;
    }

    setExpanded(expanded) {
        this._expanded = expanded;
        this._chevron.icon_name = expanded ? 'pan-down-symbolic' : 'pan-end-symbolic';
        if (expanded) {
            this.add_style_class_name('gate-device-header-expanded');
            this.add_accessible_state(Atk.StateType.EXPANDED);
        } else {
            this.remove_style_class_name('gate-device-header-expanded');
            this.remove_accessible_state(Atk.StateType.EXPANDED);
        }
    }

    update({title, subtitle, category, offline, previewText, previewTone}) {
        this._title.set_text(title);
        if (offline) this._title.add_style_class_name('gate-device-title-offline');
        else this._title.remove_style_class_name('gate-device-title-offline');

        this._subtitle.visible = Boolean(subtitle);
        if (subtitle) this._subtitle.set_text(subtitle);

        this._badge.set_text(categoryBadge(category));
        if (this._catClass) this._badge.remove_style_class_name(this._catClass);
        this._catClass = offline ? 'gate-cat-offline' : `gate-cat-${category || 'other'}`;
        this._badge.add_style_class_name(this._catClass);

        this._preview.visible = Boolean(previewText);
        if (previewText) this._preview.set_text(previewText);
        this._preview.remove_style_class_name('gate-device-preview-muted');
        this._preview.remove_style_class_name('gate-device-preview-pinned');
        if (previewTone === 'muted') this._preview.add_style_class_name('gate-device-preview-muted');
        else if (previewTone === 'pinned') this._preview.add_style_class_name('gate-device-preview-pinned');
    }
});

// Collapsible section header for multi-channel instruments.
const ChannelHeaderItem = GObject.registerClass(class ChannelHeaderItem extends StickyMenuItem {
    _init() {
        super._init({style_class: 'gate-channel-header'});
        const row = new St.BoxLayout({style_class: 'gate-channel-row', x_expand: true});
        this._chevron = new St.Icon({
            icon_name: 'pan-down-symbolic',
            icon_size: 12,
            style_class: 'gate-chevron',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._title = makeEllipsizedLabel('', 'gate-channel-title', {x_expand: true});
        this._preview = new St.Label({
            text: '',
            style_class: 'gate-channel-preview',
            y_align: Clutter.ActorAlign.CENTER,
        });
        row.add_child(this._chevron);
        row.add_child(this._title);
        row.add_child(this._preview);
        this.add_child(row);
    }

    get label() {
        return this._title;
    }

    setExpanded(expanded) {
        this._chevron.icon_name = expanded ? 'pan-down-symbolic' : 'pan-end-symbolic';
        if (expanded) this.add_accessible_state(Atk.StateType.EXPANDED);
        else this.remove_accessible_state(Atk.StateType.EXPANDED);
    }

    setPreview(text) {
        this._preview.visible = Boolean(text);
        if (text) this._preview.set_text(text);
    }
});

// Direct 1-click measurement function row: [dot] [label] [range pill?] [value] [switch].
const FunctionRowItem = GObject.registerClass({
    Signals: {
        'toggled': {param_types: [GObject.TYPE_BOOLEAN]},
        'range-clicked': {},
    },
}, class FunctionRowItem extends PopupMenu.PopupBaseMenuItem {
    _init() {
        super._init({style_class: 'gate-fn-item'});
        this.accessible_role = Atk.Role.CHECK_MENU_ITEM;
        const row = new St.BoxLayout({style_class: 'gate-fn-row', x_expand: true});
        this._dot = new St.Widget({style_class: 'gate-fn-dot', y_align: Clutter.ActorAlign.CENTER});
        this._label = makeEllipsizedLabel('', 'gate-fn-label', {x_expand: true});
        this._rangeBtn = new St.Button({
            style_class: 'gate-range-pill',
            can_focus: true,
            visible: false,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._rangeBtnLabel = new St.Label({text: '', y_align: Clutter.ActorAlign.CENTER});
        this._rangeBtn.set_child(this._rangeBtnLabel);
        this._rangeBtn.connect('clicked', () => this.emit('range-clicked'));

        this._value = new St.Label({
            text: '',
            style_class: 'gate-fn-value',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._switch = new PopupMenu.Switch(false);
        const switchBin = new St.Bin({
            child: this._switch,
            y_align: Clutter.ActorAlign.CENTER,
        });
        row.add_child(this._dot);
        row.add_child(this._label);
        row.add_child(this._rangeBtn);
        row.add_child(this._value);
        row.add_child(switchBin);
        this.add_child(row);
    }

    get label() {
        return this._label;
    }

    get state() {
        return this._switch.state;
    }

    get rangeButton() {
        return this._rangeBtn;
    }

    setToggleState(state) {
        this._switch.state = Boolean(state);
        if (state) this.add_accessible_state(Atk.StateType.CHECKED);
        else this.remove_accessible_state(Atk.StateType.CHECKED);
    }

    toggle() {
        this._switch.toggle();
        this.setToggleState(this._switch.state);
        this.emit('toggled', this._switch.state);
    }

    activate(_event) {
        if (this.sensitive) this.toggle();
    }

    vfunc_button_release_event(event) {
        const source = event.get_source?.();
        if (source && this._rangeBtn.visible && this._rangeBtn.contains(source))
            return Clutter.EVENT_PROPAGATE;
        return super.vfunc_button_release_event(event);
    }

    update({label, valueText, valueTone, activeHardware, checked, inactive}) {
        this._label.set_text(label);
        if (inactive) this._label.add_style_class_name('gate-fn-label-inactive');
        else this._label.remove_style_class_name('gate-fn-label-inactive');

        this._dot.remove_style_class_name('gate-fn-dot-active');
        this._dot.remove_style_class_name('gate-fn-dot-pinned');
        if (activeHardware) this._dot.add_style_class_name('gate-fn-dot-active');
        else if (checked) this._dot.add_style_class_name('gate-fn-dot-pinned');

        this._value.set_text(valueText);
        this._value.remove_style_class_name('gate-fn-value-muted');
        this._value.remove_style_class_name('gate-fn-value-pending');
        this._value.remove_style_class_name('gate-fn-value-warn');
        this._value.remove_style_class_name('gate-fn-value-on');
        if (valueTone === 'muted') this._value.add_style_class_name('gate-fn-value-muted');
        else if (valueTone === 'pending') this._value.add_style_class_name('gate-fn-value-pending');
        else if (valueTone === 'warn') this._value.add_style_class_name('gate-fn-value-warn');
        else if (valueTone === 'on') this._value.add_style_class_name('gate-fn-value-on');
    }

    updateRangePill({visible, text, open, active}) {
        this._rangeBtn.visible = visible;
        if (!visible) return;
        this._rangeBtnLabel.set_text(text);
        if (open) this._rangeBtn.add_style_class_name('gate-range-pill-open');
        else this._rangeBtn.remove_style_class_name('gate-range-pill-open');
        if (!active) this._rangeBtn.add_style_class_name('gate-range-pill-inactive');
        else this._rangeBtn.remove_style_class_name('gate-range-pill-inactive');
    }
});

// Inline clickable range option chip inside a RangeControlBlock.
const RangeChipButton = GObject.registerClass({
    Signals: {'chosen': {}},
}, class RangeChipButton extends St.Button {
    _init(label) {
        super._init({
            style_class: 'gate-range-chip',
            can_focus: true,
            x_expand: true,
        });
        this._label = makeEllipsizedLabel(label, '', {x_expand: true, x_align: Clutter.ActorAlign.CENTER});
        this.set_child(this._label);
        this._state = false;
        this._sensitive = true;
        this.connect('clicked', () => {
            if (this._sensitive) this.emit('chosen');
        });
    }

    get label() {
        return this._label;
    }

    get state() {
        return this._state;
    }

    get sensitive() {
        return this._sensitive;
    }

    set sensitive(value) {
        this._sensitive = Boolean(value);
        this.reactive = this._sensitive;
        this.can_focus = this._sensitive;
        if (this._sensitive) this.remove_style_class_name('gate-range-chip-disabled');
        else this.add_style_class_name('gate-range-chip-disabled');
    }

    setToggleState(selected, pending = false) {
        this._state = Boolean(selected);
        this.checked = this._state;
        if (this._state) this.add_style_class_name('gate-range-chip-active');
        else this.remove_style_class_name('gate-range-chip-active');
        if (pending) this.add_style_class_name('gate-range-chip-pending');
        else this.remove_style_class_name('gate-range-chip-pending');
    }

    activate(_event) {
        if (this._sensitive) this.emit('chosen');
    }
});

// Header row for channel-wide range controls (e.g. scope input scale).
const RangeHeaderItem = GObject.registerClass(class RangeHeaderItem extends StickyMenuItem {
    _init() {
        super._init({style_class: 'gate-range-header-item'});
        const row = new St.BoxLayout({style_class: 'gate-range-header-row', x_expand: true});
        this._label = makeEllipsizedLabel('', 'gate-range-header-label', {x_expand: true});
        this._pill = new St.Label({
            text: '',
            style_class: 'gate-range-pill',
            y_align: Clutter.ActorAlign.CENTER,
        });
        row.add_child(this._label);
        row.add_child(this._pill);
        this.add_child(row);
    }

    get label() {
        return this._label;
    }

    update(title, pillText, open) {
        this._label.set_text(title);
        this._pill.set_text(pillText);
        if (open) this._pill.add_style_class_name('gate-range-pill-open');
        else this._pill.remove_style_class_name('gate-range-pill-open');
    }
});

export default class GateExtension extends Extension {
    enable() {
        this._devices = new Map();
        this._panelChips = new Map();
        this._lastState = null;
        this._pendingSelections = new Map();
        this._pendingRanges = new Map();
        this._expandedDevices = new Set();
        this._collapsedChannels = new Set();
        this._expandedRanges = new Set();
        this._offlineExpanded = false;
        this._offlineUserToggled = false;
        this._scanning = false;
        this._selectionError = null;
        this._panelText = 'GATE · connecting';

        this._button = new PanelMenu.Button(0.0, 'GATE');
        this._button.menu.box.add_style_class_name('gate-menu-box');

        // Top bar layout: status dot + GATE title + badges + per-instrument pills.
        const panelBox = new St.BoxLayout({style_class: 'gate-panel-box', y_align: Clutter.ActorAlign.CENTER});
        const brandBox = new St.BoxLayout({style_class: 'gate-panel-brand', y_align: Clutter.ActorAlign.CENTER});
        this._panelDot = new St.Widget({style_class: 'gate-status-dot', y_align: Clutter.ActorAlign.CENTER});
        this._label = new St.Label({text: 'GATE · connecting', style_class: 'gate-panel-title', y_align: Clutter.ActorAlign.CENTER});
        this._recBadge = new St.Label({text: 'REC', style_class: 'gate-panel-rec-badge', visible: false, y_align: Clutter.ActorAlign.CENTER});
        this._staleBadge = new St.Label({text: 'STALE', style_class: 'gate-panel-stale-badge', visible: false, y_align: Clutter.ActorAlign.CENTER});
        brandBox.add_child(this._panelDot);
        brandBox.add_child(this._label);
        brandBox.add_child(this._recBadge);
        brandBox.add_child(this._staleBadge);
        this._panelChipsBox = new St.BoxLayout({style_class: 'gate-panel-chips', y_align: Clutter.ActorAlign.CENTER});
        this._moreBadge = new St.Label({text: '', style_class: 'gate-panel-more-badge', visible: false, y_align: Clutter.ActorAlign.CENTER});
        panelBox.add_child(brandBox);
        panelBox.add_child(this._panelChipsBox);
        panelBox.add_child(this._moreBadge);
        this._button.add_child(panelBox);

        // Header item: status dot, title, counts, rescan action button.
        this._headerItem = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false, style_class: 'gate-header-item'});
        const headerRow = new St.BoxLayout({style_class: 'gate-header-row', x_expand: true});
        const headerText = makeVBox({style_class: 'gate-header-text', x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        const headerTitleRow = new St.BoxLayout({style_class: 'gate-header-title-row', y_align: Clutter.ActorAlign.CENTER});
        this._headerDot = new St.Widget({style_class: 'gate-status-dot', y_align: Clutter.ActorAlign.CENTER});
        const headerTitle = new St.Label({text: 'GATE', style_class: 'gate-header-title', y_align: Clutter.ActorAlign.CENTER});
        headerTitleRow.add_child(this._headerDot);
        headerTitleRow.add_child(headerTitle);
        this._detailsLabel = makeEllipsizedLabel('Waiting for acquisition service', 'gate-header-subtitle', {x_expand: true});
        headerText.add_child(headerTitleRow);
        headerText.add_child(this._detailsLabel);

        const headerActions = new St.BoxLayout({style_class: 'gate-header-actions', y_align: Clutter.ActorAlign.CENTER});
        this._scanBtn = new St.Button({
            style_class: 'gate-icon-btn',
            can_focus: true,
            accessible_name: 'Scan for instruments',
            child: new St.Icon({icon_name: 'view-refresh-symbolic', icon_size: 15}),
        });
        this._scanBtn.connect('clicked', () => this._triggerScan());
        headerActions.add_child(this._scanBtn);

        headerRow.add_child(headerText);
        headerRow.add_child(headerActions);
        this._headerItem.add_child(headerRow);
        this._button.menu.addMenuItem(this._headerItem);

        // Keep _details.label compatibility handle pointing at the subtitle/banner status.
        this._details = {label: this._detailsLabel};

        // Wrapped status / error banner (hidden when idle).
        this._bannerItem = new PopupMenu.PopupBaseMenuItem({
            reactive: false,
            can_focus: false,
            style_class: 'gate-banner-item',
        });
        this._bannerItem.visible = false;
        this._bannerBox = new St.BoxLayout({style_class: 'gate-banner-box', x_expand: true});
        this._bannerLabel = makeWrappedLabel('', 'gate-banner-text');
        this._bannerDismiss = new St.Button({
            style_class: 'gate-banner-dismiss',
            can_focus: true,
            visible: false,
            accessible_name: 'Dismiss error',
            y_align: Clutter.ActorAlign.START,
            child: new St.Icon({icon_name: 'window-close-symbolic', icon_size: 14}),
        });
        this._bannerDismiss.connect('clicked', () => {
            this._selectionError = null;
            if (this._lastState) this._render(this._lastState);
        });
        this._bannerBox.add_child(this._bannerLabel);
        this._bannerBox.add_child(this._bannerDismiss);
        this._bannerItem.add_child(this._bannerBox);
        this._button.menu.addMenuItem(this._bannerItem);

        this._button.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        // Main device container: live instruments, empty state, and collapsible offline drawer.
        this._deviceSection = new PopupMenu.PopupMenuSection();
        this._button.menu.addMenuItem(this._deviceSection);

        this._empty = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false, style_class: 'gate-empty-item'});
        const emptyCol = makeVBox({x_expand: true});
        emptyCol.add_child(new St.Label({text: 'No instruments connected', style_class: 'gate-empty-title'}));
        emptyCol.add_child(new St.Label({text: 'Connect equipment or open GATE to configure devices.', style_class: 'gate-empty-sub'}));
        this._empty.add_child(emptyCol);
        this._deviceSection.addMenuItem(this._empty);

        this._liveSection = new PopupMenu.PopupMenuSection();
        this._deviceSection.addMenuItem(this._liveSection);

        this._offlineSeparator = new PopupMenu.PopupSeparatorMenuItem();
        this._offlineSeparator.visible = false;
        this._deviceSection.addMenuItem(this._offlineSeparator);

        this._offlineHeader = new StickyMenuItem({style_class: 'gate-offline-header'});
        this._offlineHeader.visible = false;
        const offlineRow = new St.BoxLayout({style_class: 'gate-offline-row', x_expand: true});
        this._offlineChevron = new St.Icon({
            icon_name: 'pan-end-symbolic',
            icon_size: 13,
            style_class: 'gate-chevron',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._offlineTitle = new St.Label({
            text: 'Offline instruments',
            style_class: 'gate-offline-title',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._offlineBadge = new St.Label({
            text: '',
            style_class: 'gate-offline-badge',
            visible: false,
            y_align: Clutter.ActorAlign.CENTER,
        });
        offlineRow.add_child(this._offlineChevron);
        offlineRow.add_child(this._offlineTitle);
        offlineRow.add_child(this._offlineBadge);
        this._offlineHeader.add_child(offlineRow);
        this._offlineHeader.connect('sticky-activate', () => {
            this._offlineUserToggled = true;
            this._offlineExpanded = !this._offlineExpanded;
            this._syncOfflineVisibility();
        });
        this._deviceSection.addMenuItem(this._offlineHeader);

        this._offlineSection = new PopupMenu.PopupMenuSection();
        this._offlineSection.actor.visible = false;
        this._deviceSection.addMenuItem(this._offlineSection);

        // Footer bar: Clear top bar + Open GATE.
        this._button.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const footerItem = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false, style_class: 'gate-footer-item'});
        const footerRow = new St.BoxLayout({style_class: 'gate-footer-row', x_expand: true});

        this._clearBtn = new St.Button({
            style_class: 'gate-footer-btn',
            can_focus: true,
            visible: false,
            x_expand: true,
            label: 'Hide all top-bar readings',
        });
        this._clearBtn.connect('clicked', () => this._clearAllSelections());

        this._openBtn = new St.Button({
            style_class: 'gate-footer-btn gate-footer-btn-primary',
            can_focus: true,
            x_expand: true,
            label: 'Open GATE',
        });
        this._openBtn.connect('clicked', () => {
            this._button.menu.close(true);
            const info = Gio.DesktopAppInfo.new('io.github.MAWoodMain.GATE.desktop');
            if (info) info.launch([], null);
        });

        footerRow.add_child(this._clearBtn);
        footerRow.add_child(this._openBtn);
        this._quitBtn = new St.Button({
            style_class: 'gate-footer-btn', can_focus: true, label: 'Quit',
            accessible_name: 'Quit GATE and stop the service',
        });
        this._quitBtn.connect('clicked', () => this._confirmQuit());
        footerRow.add_child(this._quitBtn);
        footerItem.add_child(footerRow);
        this._button.menu.addMenuItem(footerItem);

        Main.panel.addToStatusArea(this.uuid, this._button);
        this._cancellable = new Gio.Cancellable();
        this._pending = false;
        this._paused = false;
        this._monitor = false;
        this._lastRefresh = 0;
        this._changedId = Gio.DBus.session.signal_subscribe(
            BUS, BUS, 'Changed', PATH, null, Gio.DBusSignalFlags.NONE, () => {
                this._monitor = true;
                this._refresh();
            });
        this._startPolling();
    }

    _confirmQuit() {
        if (this._quitDialog || !this._quitBtn.reactive) return;
        this._button.menu.close(false);
        const dialog = new ModalDialog.ModalDialog();
        this._quitDialog = dialog;
        dialog.contentLayout.add_child(new Dialog.MessageDialogContent({
            title: 'Quit GATE?',
            description: 'This stops the background service, ends any recording or experiment and removes the top-bar widget. Check instrument outputs before quitting. Start the service in GATE to restore the widget.',
        }));
        dialog.setButtons([
            {label: 'Cancel', key: Clutter.KEY_Escape, default: true, action: () => dialog.close()},
            {label: 'Quit GATE', action: () => {
                dialog.close();
                this._stopService();
            }},
        ]);
        dialog.connect('destroy', () => {
            if (this._quitDialog === dialog) this._quitDialog = null;
        });
        if (!dialog.open()) dialog.destroy();
    }

    _stopService() {
        this._quitBtn.reactive = false;
        const lifetime = this._cancellable;
        const failed = error => {
            this._quitBtn.reactive = true;
            Main.notifyError('Could not stop GATE', String(error));
        };
        try {
            const proc = Gio.Subprocess.new(['systemctl', '--user', 'stop', 'gate.service'],
                Gio.SubprocessFlags.STDERR_PIPE);
            proc.communicate_utf8_async(null, lifetime, (process, result) => {
                if (this._cancellable !== lifetime) return;
                try {
                    const [, , stderr] = process.communicate_utf8_finish(result);
                    if (!process.get_successful()) return failed(stderr.trim() || 'Service stop failed');
                    this._suspendWidget();
                } catch (error) {
                    failed(error);
                }
            });
        } catch (error) {
            failed(error);
        }
    }

    _suspendWidget() {
        this._paused = true;
        if (this._timer) GLib.source_remove(this._timer);
        this._timer = null;
        this._button.hide();
        // Stay dormant until the service owns its bus name again. Never
        // auto-start the service or change the user's enabled extensions.
        this._watch = Gio.bus_watch_name(Gio.BusType.SESSION, BUS, Gio.BusNameWatcherFlags.NONE,
            () => this._resumeWidget(), null);
    }

    _resumeWidget() {
        if (!this._paused || !this._button) return;
        Gio.bus_unwatch_name(this._watch);
        this._watch = null;
        this._paused = false;
        this._quitBtn.reactive = true;
        this._offline();
        this._button.show();
        this._startPolling();
    }

    _startPolling() {
        // Keep polling as a watchdog and for older services without signals.
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1, () => {
            if (GLib.get_monotonic_time() - this._lastRefresh >= 900000)
                this._refresh();
            return GLib.SOURCE_CONTINUE;
        });
        this._refresh();
    }

    _syncOfflineVisibility() {
        this._offlineChevron.icon_name = this._offlineExpanded ? 'pan-down-symbolic' : 'pan-end-symbolic';
        this._offlineSection.actor.visible = this._offlineHeader.visible && this._offlineExpanded;
    }

    _functions(instrument) {
        return instrument.functions?.length
            ? instrument.functions
            : instrument.readings.map(reading => ({
                id: reading.channel,
                channel: reading.channel,
                label: channelName(reading.channel),
                configurable: false,
                instrument_channel: /^(C\d+)\./.exec(reading.channel)?.[1] ?? 'primary',
            }));
    }

    _allInstruments(state) {
        const instruments = [...state.instruments];
        const ids = new Set(instruments.map(instrument => instrument.id));
        for (const [id, profile] of Object.entries(state.instrument_profiles ?? {})) {
            if (ids.has(id) || !profile.functions?.length) continue;
            instruments.push({
                id,
                name: profile.identity,
                custom_name: profile.name,
                serial: profile.serial,
                category: profile.category,
                simulated: id.startsWith('demo:'),
                functions: profile.functions,
                settings: profile.settings,
                readings: [],
                offline: true,
                channels: profile.channels,
                range_controls: profile.range_controls,
                range_unavailable_reason: profile.range_unavailable_reason,
                current_function: profile.settings?.function,
                current_functions: profile.settings?.channel_functions ?? {},
            });
        }
        return instruments;
    }

    _selectionFor(state, instrument) {
        const settings = state.instrument_profiles?.[instrument.id]?.settings ?? instrument.settings ?? {};
        // An explicit empty list means hidden, rather than falling back to a reading.
        if (Array.isArray(settings.display_functions)) return new Set(settings.display_functions);
        const functions = this._functions(instrument);
        const channelFunctions = {...(instrument.current_functions ?? {}), ...(settings.channel_functions ?? {})};
        const active = functions.filter(fn => channelFunctions[fn.instrument_channel ?? 'primary'] === fn.id);
        if (active.length) return new Set(active.map(fn => fn.id));
        const current = functions.find(fn => fn.id === settings.function) ??
            functions.find(fn => fn.id === instrument.current_function) ??
            functions.find(fn => instrument.readings.some(reading => reading.channel === fn.channel)) ?? functions[0];
        return new Set(current ? [current.id] : []);
    }

    _readingFor(instrument, fn) {
        const ch = fn.instrument_channel ?? 'primary';
        const current = instrument.current_functions?.[ch] ??
            (ch === 'primary' ? instrument.current_function : null);
        return ((!fn.configurable || !current || current === fn.id)
            ? instrument.readings.find(r => (r.channel === fn.channel && (!fn.unit || r.unit === fn.unit)) ||
                r.channel.startsWith(`${fn.channel}.mod`))
            : null) ??
            (fn.configurable && current === fn.id
                ? instrument.readings.find(r => r.channel.startsWith('primary.'))
                : null);
    }

    _instrumentPreview(instrument, functions, selected) {
        if (instrument.offline) {
            return selected.size > 0
                ? {text: `${selected.size} pinned`, tone: 'pinned'}
                : {text: 'Offline', tone: 'muted'};
        }
        if (instrument.error) return {text: 'Error', tone: 'muted'};
        if (instrument.category === 'power_supply') {
            const byKey = new Map(instrument.readings.map(r => [r.channel.split('.').at(-1), r]));
            const parts = [];
            if (byKey.has('voltage')) parts.push(formatReading(byKey.get('voltage')).text);
            if (byKey.has('current')) parts.push(formatReading(byKey.get('current')).text);
            if (byKey.has('output_enabled')) parts.push(formatReading(byKey.get('output_enabled')).text);
            if (parts.length) return {text: parts.join(' · '), tone: 'normal'};
        }
        const preferred = [];
        for (const fn of functions) {
            if (!selected.has(fn.id)) continue;
            const reading = this._readingFor(instrument, fn);
            if (reading) preferred.push(formatReading(reading).text);
            if (preferred.length >= 2) break;
        }
        if (preferred.length) return {text: preferred.join(' · '), tone: 'normal'};
        for (const fn of functions) {
            const reading = this._readingFor(instrument, fn);
            if (reading && reading.value !== null && reading.quality === 'ok')
                return {text: formatReading(reading).text, tone: 'normal'};
        }
        const firstReading = instrument.readings.find(r => r.value !== null && r.quality === 'ok') ?? instrument.readings[0];
        if (firstReading) return {text: formatReading(firstReading).text, tone: firstReading.quality === 'ok' ? 'normal' : 'muted'};
        return {text: '', tone: 'muted'};
    }

    _channelPreview(instrument, channelFunctions) {
        if (instrument.offline) return '';
        for (const fn of channelFunctions) {
            const reading = this._readingFor(instrument, fn);
            if (reading && reading.value !== null && reading.quality === 'ok')
                return formatReading(reading).text;
        }
        return '';
    }

    _setDotTone(dot, tone) {
        dot.remove_style_class_name('gate-dot-live');
        dot.remove_style_class_name('gate-dot-recording');
        dot.remove_style_class_name('gate-dot-stale');
        dot.remove_style_class_name('gate-dot-offline');
        if (tone) dot.add_style_class_name(`gate-dot-${tone}`);
    }

    _createDeviceCard(instrument, targetSection, position) {
        const section = new PopupMenu.PopupMenuSection();
        const header = new InstrumentHeaderItem();
        const body = new PopupMenu.PopupMenuSection();
        body.actor.add_style_class_name('gate-device-body');
        section.addMenuItem(header);
        section.addMenuItem(body);
        targetSection.addMenuItem(section, position);

        const device = {
            id: instrument.id,
            offline: Boolean(instrument.offline),
            section,
            item: header,
            body,
            channels: new Map(),
            functions: new Map(),
            outputItem: null,
            rangeNote: null,
        };

        const syncOpen = () => {
            const open = this._expandedDevices.has(instrument.id);
            header.setExpanded(open);
            body.actor.visible = open;
        };
        device.setExpanded = expanded => {
            if (expanded) this._expandedDevices.add(instrument.id);
            else this._expandedDevices.delete(instrument.id);
            syncOpen();
        };
        device.isExpanded = () => this._expandedDevices.has(instrument.id);
        header.connect('sticky-activate', () => device.setExpanded(!device.isExpanded()));
        syncOpen();
        return device;
    }

    _render(state) {
        this._lastState = state;
        for (const [instrument, pending] of this._pendingSelections) {
            const result = state.commands?.[pending.request];
            if (result?.state === 'succeeded' || result?.state === 'failed') {
                this._pendingSelections.delete(instrument);
                if (result.state === 'failed') this._selectionError = `Could not update measurements: ${result.error}`;
            }
        }
        for (const [instrument, pending] of this._pendingRanges) {
            const result = state.commands?.[pending.request];
            if (result?.state === 'succeeded' || result?.state === 'failed') {
                this._pendingRanges.delete(instrument);
                if (result.state === 'failed') this._selectionError = `Could not update range: ${result.error}`;
            }
        }
        if (this._scanRequest) {
            const result = state.commands?.[this._scanRequest];
            if (result?.state === 'succeeded' || result?.state === 'failed') {
                this._scanRequest = null;
                this._scanning = false;
                if (result.state === 'failed') this._selectionError = `Scan failed: ${result.error}`;
            }
        }

        const stale = Date.now() - state.updated_utc_ns / 1e6 > Math.max(5000, (state.interval_s ?? 1) * 2000);
        const experimentActive = Boolean(state.experiment_run?.active || state.experiment_run?.state === 'running' || state.experiment_sequence?.state === 'running');

        const instruments = this._allInstruments(state).sort((a, b) =>
            Number(Boolean(a.offline)) - Number(Boolean(b.offline)) ||
            Number(a.simulated) - Number(b.simulated) ||
            deviceName(a).localeCompare(deviceName(b)) ||
            a.id.localeCompare(b.id));

        const ids = new Set(instruments.map(instrument => instrument.id));
        for (const [id, device] of this._devices) {
            const match = instruments.find(inst => inst.id === id);
            if (!ids.has(id) || Boolean(match.offline) !== device.offline) {
                device.section.destroy();
                this._devices.delete(id);
            }
        }

        const liveInstruments = instruments.filter(i => !i.offline);
        const offlineInstruments = instruments.filter(i => i.offline);

        // If there are only offline profiles and the user hasn't toggled manually, expand them so they aren't hidden.
        if (!this._offlineUserToggled)
            this._offlineExpanded = liveInstruments.length === 0 && offlineInstruments.length > 0;

        let totalPinned = 0;
        let offlinePinned = 0;
        const panelEntries = [];

        const renderList = (list, targetSection) => {
            list.forEach((instrument, position) => {
                let device = this._devices.get(instrument.id);
                if (!device) {
                    device = this._createDeviceCard(instrument, targetSection, position);
                    this._devices.set(instrument.id, device);
                }

                // Output launcher button at top of instrument body.
                if (instrument.output_control_supported && !device.outputItem) {
                    const outItem = new PopupMenu.PopupBaseMenuItem({style_class: 'gate-output-item'});
                    const outRow = new St.BoxLayout({style_class: 'gate-output-row', x_expand: true});
                    outRow.add_child(new St.Icon({
                        icon_name: 'emblem-system-symbolic',
                        icon_size: 14,
                        y_align: Clutter.ActorAlign.CENTER,
                    }));
                    outRow.add_child(new St.Label({
                        text: 'Configure output…',
                        style_class: 'gate-output-label',
                        x_expand: true,
                        y_align: Clutter.ActorAlign.CENTER,
                    }));
                    outItem.add_child(outRow);
                    outItem.connect('activate', () => {
                        try {
                            const info = Gio.DesktopAppInfo.new('io.github.MAWoodMain.GATE.desktop');
                            const executable = info?.get_executable() ?? GLib.find_program_in_path('gate');
                            if (!executable) throw new Error('GATE launcher is not installed');
                            Gio.Subprocess.new([executable, 'gui', '--output', instrument.id], Gio.SubprocessFlags.NONE);
                        } catch (error) {
                            Main.notify('GATE', `Could not open output controls: ${error.message}`);
                        }
                    });
                    device.outputItem = outItem;
                    device.body.addMenuItem(outItem, 0);
                }
                if (device.outputItem)
                    device.outputItem.sensitive = Boolean(instrument.output_control_supported && !instrument.offline && !experimentActive);

                const title = deviceName(instrument);
                const serial = instrument.serial ?? (!instrument.custom_name ? instrument.name.split(',')[2]?.trim() : null);
                const functions = this._functions(instrument);
                const selected = this._selectionFor(state, instrument);
                const pending = this._pendingSelections.get(instrument.id);
                const busy = Boolean(pending || this._pendingRanges.has(instrument.id));
                const checked = pending ? new Set(pending.functions) : selected;
                const settings = state.instrument_profiles?.[instrument.id]?.settings ?? instrument.settings ?? {};
                const controls = instrument.range_controls ?? [];

                totalPinned += selected.size;
                if (instrument.offline) offlinePinned += selected.size;

                const subParts = [];
                if (!instrument.simulated && serial) subParts.push(serial);
                if (selected.size > 0 && !instrument.offline) subParts.push(`${selected.size} in top bar`);
                const preview = this._instrumentPreview(instrument, functions, selected);
                device.item.update({
                    title,
                    subtitle: subParts.join(' · '),
                    category: instrument.category,
                    offline: Boolean(instrument.offline),
                    previewText: preview.text,
                    previewTone: preview.tone,
                });

                // Build channel catalog.
                const channelDefinitions = new Map((instrument.channels ?? []).map(channel => [channel.id, channel]));
                for (const fn of functions) {
                    const channel = fn.instrument_channel ?? 'primary';
                    if (!channelDefinitions.has(channel)) channelDefinitions.set(channel, {id: channel, label: channelName(channel)});
                }
                for (const control of controls) {
                    const channel = control.instrument_channel ?? 'primary';
                    if (!channelDefinitions.has(channel)) channelDefinitions.set(channel, {id: channel, label: channelName(channel)});
                }
                const multiChannel = channelDefinitions.size > 1;

                for (const [id, row] of device.functions) {
                    const fn = functions.find(item => item.id === id);
                    if (!fn || (fn.instrument_channel ?? 'primary') !== row.channel) {
                        row.section.destroy();
                        device.functions.delete(id);
                    }
                }
                for (const [channelId, ch] of device.channels) {
                    if (!channelDefinitions.has(channelId)) {
                        ch.section.destroy();
                        device.channels.delete(channelId);
                    }
                }

                for (const [channelId, definition] of channelDefinitions) {
                    let ch = device.channels.get(channelId);
                    if (!ch) {
                        const section = new PopupMenu.PopupMenuSection();
                        const header = new ChannelHeaderItem();
                        const body = new PopupMenu.PopupMenuSection();
                        const rangeSection = new PopupMenu.PopupMenuSection();
                        const fnSection = new PopupMenu.PopupMenuSection();
                        body.addMenuItem(rangeSection);
                        body.addMenuItem(fnSection);
                        section.addMenuItem(header);
                        section.addMenuItem(body);
                        device.body.addMenuItem(section);

                        const chKey = `${instrument.id}\0${channelId}`;
                        ch = {
                            id: channelId,
                            section,
                            item: header,
                            body,
                            rangeSection,
                            fnSection,
                            rangeMenus: new Map(),
                            setExpanded: expanded => {
                                if (expanded) {
                                    this._collapsedChannels.delete(chKey);
                                } else {
                                    this._collapsedChannels.add(chKey);
                                    for (const controlId of ch.rangeMenus.keys())
                                        this._expandedRanges.delete(`${instrument.id}\0${controlId}`);
                                    for (const fnRow of device.functions.values()) {
                                        if (fnRow.channel !== channelId) continue;
                                        for (const controlId of fnRow.rangeMenus.keys())
                                            this._expandedRanges.delete(`${instrument.id}\0${controlId}`);
                                    }
                                }
                                header.setExpanded(expanded);
                                body.actor.visible = expanded;
                            },
                            isExpanded: () => !this._collapsedChannels.has(chKey),
                        };
                        header.connect('sticky-activate', () => ch.setExpanded(!ch.isExpanded()));
                        device.channels.set(channelId, ch);
                    }
                    ch.item.visible = multiChannel;
                    ch.item.label.set_text(definition.label.toUpperCase());
                    const chFns = functions.filter(f => (f.instrument_channel ?? 'primary') === channelId);
                    const chExpanded = multiChannel ? ch.isExpanded() : true;
                    ch.item.setExpanded(chExpanded);
                    ch.body.actor.visible = chExpanded;
                    ch.item.setPreview(multiChannel && !chExpanded ? this._channelPreview(instrument, chFns) : '');

                    this._renderChannelRanges(
                        ch, ch.rangeSection, instrument,
                        controls.filter(control => (control.instrument_channel ?? 'primary') === channelId && !control.function),
                        settings, busy || experimentActive);
                }

                const shown = [];
                functions.forEach(fn => {
                    const chId = fn.instrument_channel ?? 'primary';
                    const ch = device.channels.get(chId);
                    let row = device.functions.get(fn.id);
                    if (!row) {
                        const section = new PopupMenu.PopupMenuSection();
                        const item = new FunctionRowItem();
                        const rangeSection = new PopupMenu.PopupMenuSection();
                        section.addMenuItem(item);
                        section.addMenuItem(rangeSection);
                        ch.fnSection.addMenuItem(section);

                        row = {
                            section,
                            item,
                            rangeSection,
                            channel: chId,
                            rangeMenus: new Map(),
                        };
                        device.functions.set(fn.id, row);
                        item.connect('toggled', () => {
                            if (!this._syncingMenu) this._activateFunction(instrument.id, row.definition);
                        });
                        item.connect('range-clicked', () => {
                            const fnControls = row.rangeControls ?? [];
                            if (!fnControls.length) return;
                            const key = `${instrument.id}\0${fnControls[0].id}`;
                            if (this._expandedRanges.has(key)) this._expandedRanges.delete(key);
                            else this._expandedRanges.add(key);
                            if (this._lastState) this._render(this._lastState);
                        });
                    }
                    row.definition = fn;
                    const fnControls = controls.filter(control =>
                        control.function === fn.id && (control.instrument_channel ?? 'primary') === chId);
                    row.rangeControls = fnControls;

                    const current = instrument.current_functions?.[chId] ??
                        (chId === 'primary' ? instrument.current_function : null);
                    const reading = this._readingFor(instrument, fn);
                    const switching = pending && checked.has(fn.id) && !selected.has(fn.id);
                    let valueText;
                    let valueTone;
                    if (switching) {
                        valueText = instrument.offline ? 'saving…' : 'switching…';
                        valueTone = 'pending';
                    } else if (reading) {
                        const formatted = formatReading(reading);
                        valueText = formatted.text;
                        valueTone = formatted.tone;
                    } else if (instrument.offline) {
                        valueText = 'offline';
                        valueTone = 'muted';
                    } else {
                        valueText = 'inactive';
                        valueTone = 'muted';
                    }

                    const fullLabel = fn.label === fn.channel ? channelName(fn.channel) : fn.label;
                    const chDef = channelDefinitions.get(chId);
                    const displayLabel = multiChannel
                        ? stripChannelPrefix(fullLabel, chId, chDef?.label)
                        : fullLabel;
                    const activeHardware = Boolean(!instrument.offline && fn.configurable && current === fn.id);

                    row.item.update({
                        label: displayLabel,
                        valueText,
                        valueTone,
                        activeHardware,
                        checked: checked.has(fn.id),
                        inactive: Boolean(!reading && !switching),
                    });
                    row.item.sensitive = !busy && !experimentActive;
                    this._syncingMenu = true;
                    row.item.setToggleState(checked.has(fn.id));
                    this._syncingMenu = false;

                    // Function-specific inline range pill + expandable chip tray.
                    this._renderFunctionRanges(row, instrument, fnControls, settings, busy || experimentActive);

                    if (selected.has(fn.id)) {
                        const panelVal = reading
                            ? formatReading(reading)
                            : {text: instrument.offline ? 'offline' : 'inactive', tone: 'muted'};
                        shown.push({
                            id: fn.id,
                            shortLabel: shortFunctionLabel(fn, multiChannel),
                            fullLabel,
                            value: panelVal.text,
                            tone: panelVal.tone,
                        });
                    }
                });

                // Single subtle range-unavailable note at the bottom of the instrument (only when 0 ranges exist).
                if (!device.rangeNote) {
                    const noteItem = new PopupMenu.PopupBaseMenuItem({
                        reactive: false,
                        can_focus: false,
                        style_class: 'gate-range-note-item',
                    });
                    const noteLabel = makeWrappedLabel('', 'gate-range-note');
                    noteItem.add_child(noteLabel);
                    device.body.addMenuItem(noteItem);
                    device.rangeNote = {item: noteItem, label: noteLabel};
                }
                const noRanges = controls.length === 0;
                device.rangeNote.item.visible = noRanges;
                if (noRanges) {
                    device.rangeNote.label.set_text(
                        instrument.range_unavailable_reason || 'Range selection unavailable for this instrument.');
                }

                if (shown.length) {
                    panelEntries.push({
                        id: instrument.id,
                        title,
                        shortTitle: panelDeviceName(instrument),
                        offline: Boolean(instrument.offline),
                        readings: shown,
                    });
                }
            });
        };

        renderList(liveInstruments, this._liveSection);
        renderList(offlineInstruments, this._offlineSection);

        this._empty.visible = instruments.length === 0;
        const hasOffline = offlineInstruments.length > 0;
        this._offlineSeparator.visible = hasOffline && liveInstruments.length > 0;
        this._offlineHeader.visible = hasOffline;
        if (hasOffline) {
            this._offlineTitle.set_text(`Offline instruments (${offlineInstruments.length})`);
            this._offlineBadge.visible = offlinePinned > 0;
            if (offlinePinned > 0) this._offlineBadge.set_text(`${offlinePinned} pinned`);
        }
        this._syncOfflineVisibility();

        // Update top bar pills & status.
        this._renderPanel(state, stale, panelEntries);

        // Update header status & banner.
        const dotTone = stale ? 'stale' : state.recording ? 'recording' : liveInstruments.length > 0 ? 'live' : 'offline';
        this._setDotTone(this._panelDot, dotTone);
        this._setDotTone(this._headerDot, dotTone);

        const countParts = [];
        if (liveInstruments.length > 0) countParts.push(`${liveInstruments.length} connected`);
        else countParts.push('No live instruments');
        if (offlineInstruments.length > 0) countParts.push(`${offlineInstruments.length} offline`);
        const stateLabel = stale ? 'Stale' : state.recording ? 'Recording' : 'Live';
        this._detailsLabel.set_text(`${stateLabel} · ${countParts.join(' · ')}`);

        this._scanBtn.reactive = !this._scanning && !experimentActive;
        this._scanBtn.can_focus = this._scanBtn.reactive;
        this._clearBtn.visible = totalPinned > 0;
        this._clearBtn.reactive = totalPinned > 0 && !experimentActive && this._pendingSelections.size === 0;
        this._clearBtn.can_focus = this._clearBtn.reactive;

        this._renderBanner(state, experimentActive);
    }

    _renderPanel(state, stale, panelEntries) {
        this._recBadge.visible = Boolean(state.recording);
        this._staleBadge.visible = Boolean(stale && panelEntries.length > 0);
        this._label.set_text('GATE');
        this._label.visible = panelEntries.length <= 1;

        const activeIds = new Set(panelEntries.map(entry => entry.id));
        for (const [id, chip] of this._panelChips) {
            if (!activeIds.has(id)) {
                chip.box.destroy();
                this._panelChips.delete(id);
            }
        }

        const monitorWidth = Main.layoutManager.primaryMonitor?.width ?? 1280;
        const budget = Math.max(220, Math.floor(monitorWidth / 2 - 230));
        let usedWidth = (this._label.visible ? 56 : 18) +
            (this._recBadge.visible ? 36 : 0) +
            (this._staleBadge.visible ? 48 : 0);
        let hiddenChips = 0;

        const textParts = [];
        panelEntries.forEach((entry, index) => {
            let chip = this._panelChips.get(entry.id);
            if (!chip) {
                const box = new St.BoxLayout({style_class: 'gate-panel-chip', y_align: Clutter.ActorAlign.CENTER});
                const devLabel = new St.Label({style_class: 'gate-chip-device', y_align: Clutter.ActorAlign.CENTER});
                devLabel.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
                const readingsBox = new St.BoxLayout({style_class: 'gate-chip-readings', y_align: Clutter.ActorAlign.CENTER});
                box.add_child(devLabel);
                box.add_child(readingsBox);
                this._panelChipsBox.insert_child_at_index(box, index);
                chip = {box, devLabel, readingsBox, items: new Map()};
                this._panelChips.set(entry.id, chip);
            }
            const displayDev = entry.shortTitle.length > 16
                ? `${entry.shortTitle.slice(0, 15)}…`
                : entry.shortTitle;
            chip.devLabel.set_text(displayDev);

            const hasWarn = entry.readings.some(r => r.tone === 'warn');
            chip.box.remove_style_class_name('gate-panel-chip-offline');
            chip.box.remove_style_class_name('gate-panel-chip-warn');
            if (entry.offline) chip.box.add_style_class_name('gate-panel-chip-offline');
            else if (hasWarn) chip.box.add_style_class_name('gate-panel-chip-warn');

            const readingIds = new Set(entry.readings.map(r => r.id));
            for (const [rid, item] of chip.items) {
                if (!readingIds.has(rid)) {
                    item.box.destroy();
                    chip.items.delete(rid);
                }
            }

            const entryText = [];
            let readingChars = 0;
            entry.readings.forEach((reading, rIndex) => {
                let item = chip.items.get(reading.id);
                if (!item) {
                    const rBox = new St.BoxLayout({style_class: 'gate-chip-reading', y_align: Clutter.ActorAlign.CENTER});
                    const rLabel = new St.Label({style_class: 'gate-chip-label', y_align: Clutter.ActorAlign.CENTER});
                    rLabel.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
                    const rValue = new St.Label({style_class: 'gate-chip-value', y_align: Clutter.ActorAlign.CENTER});
                    rValue.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
                    rBox.add_child(rLabel);
                    rBox.add_child(rValue);
                    chip.readingsBox.insert_child_at_index(rBox, rIndex);
                    item = {box: rBox, label: rLabel, value: rValue};
                    chip.items.set(reading.id, item);
                }
                item.label.visible = Boolean(reading.shortLabel);
                if (reading.shortLabel) item.label.set_text(reading.shortLabel);
                item.value.set_text(reading.value);
                item.value.remove_style_class_name('gate-chip-value-muted');
                item.value.remove_style_class_name('gate-chip-value-warn');
                item.value.remove_style_class_name('gate-chip-value-on');
                if (reading.tone === 'muted' || entry.offline) item.value.add_style_class_name('gate-chip-value-muted');
                else if (reading.tone === 'warn') item.value.add_style_class_name('gate-chip-value-warn');
                else if (reading.tone === 'on') item.value.add_style_class_name('gate-chip-value-on');

                readingChars += (reading.shortLabel ? reading.shortLabel.length + 1 : 0) + reading.value.length;
                entryText.push(reading.shortLabel ? `${reading.shortLabel} ${reading.value}` : reading.value);
            });
            textParts.push(`${entry.title} · ${entryText.join(' · ')}`);

            const estWidth = Math.ceil(displayDev.length * 6.8 + readingChars * 7.6 + entry.readings.length * 8 + 26);
            const reserveMore = index < panelEntries.length - 1 ? 36 : 0;
            if (index === 0 || (hiddenChips === 0 && usedWidth + estWidth + reserveMore <= budget)) {
                chip.box.visible = true;
                usedWidth += estWidth;
            } else {
                chip.box.visible = false;
                hiddenChips += 1;
            }
        });

        this._moreBadge.visible = hiddenChips > 0;
        if (hiddenChips > 0) this._moreBadge.set_text(`+${hiddenChips}`);

        const prefix = `GATE${state.recording ? ' ●' : ''}`;
        this._panelText = textParts.length
            ? `${prefix} · ${stale ? 'STALE · ' : ''}${textParts.join(' | ')}`
            : prefix;
        this._button.accessible_name = this._panelText;
    }

    _renderBanner(state, experimentActive) {
        this._bannerBox.remove_style_class_name('gate-banner-error');
        this._bannerBox.remove_style_class_name('gate-banner-warn');
        this._bannerBox.remove_style_class_name('gate-banner-busy');

        if (this._selectionError) {
            this._bannerItem.visible = true;
            this._bannerBox.add_style_class_name('gate-banner-error');
            this._bannerLabel.set_text(this._selectionError);
            this._bannerDismiss.visible = true;
            return;
        }
        if (this._scanning) {
            this._bannerItem.visible = true;
            this._bannerBox.add_style_class_name('gate-banner-busy');
            this._bannerLabel.set_text('Scanning for instruments…');
            this._bannerDismiss.visible = false;
            return;
        }
        if (this._pendingSelections.size || this._pendingRanges.size) {
            this._bannerItem.visible = true;
            this._bannerBox.add_style_class_name('gate-banner-busy');
            this._bannerLabel.set_text('Updating instrument settings…');
            this._bannerDismiss.visible = false;
            return;
        }
        if (experimentActive) {
            this._bannerItem.visible = true;
            this._bannerBox.add_style_class_name('gate-banner-busy');
            this._bannerLabel.set_text('Experiment running — instrument controls locked');
            this._bannerDismiss.visible = false;
            return;
        }
        const status = (state.status ?? '').trim();
        const routineStatuses = new Set([
            '', 'Ready', 'Instrument settings saved', 'Instrument range selected',
            'Acquisition settings saved',
        ]);
        if (status && !routineStatuses.has(status) && !status.endsWith('selected')) {
            this._bannerItem.visible = true;
            this._bannerBox.add_style_class_name('gate-banner-warn');
            this._bannerLabel.set_text(status);
            this._bannerDismiss.visible = false;
            return;
        }
        this._bannerItem.visible = false;
    }

    _rangeSummary(instrument, control, settings) {
        const automatic = control.options.find(option => option.automatic);
        const saved = settings.ranges?.[control.id];
        const selected = saved ?? automatic?.id;
        const choice = control.options.find(option => option.id === selected);
        const pending = this._pendingRanges.get(instrument.id);
        const changing = pending?.control === control.id;
        const pillText = changing
            ? 'setting…'
            : choice
                ? `${choice.automatic ? 'Auto' : choice.label}${saved === undefined ? ' · default' : ''}`
                : 'Instrument setting';
        return {selected, choice, changing, pending, pillText};
    }

    _populateRangeTray(row, instrument, control, selected, pending, active, busy) {
        const optionIds = control.options.map(o => o.id).join('\0');
        if (row.optionSignature !== optionIds) {
            row.gridBox.destroy_all_children();
            row.options.clear();
            row.optionSignature = optionIds;

            const maxLen = control.options.reduce((max, opt) =>
                Math.max(max, (opt.automatic ? 'Auto' : opt.label).length), 0);
            const columns = maxLen > 18 ? 1 : maxLen > 10 ? 2 : 3;

            let gridRow = null;
            control.options.forEach((option, idx) => {
                if (idx % columns === 0) {
                    gridRow = new St.BoxLayout({style_class: 'gate-range-grid-row', x_expand: true});
                    row.gridBox.add_child(gridRow);
                }
                const chip = new RangeChipButton(option.automatic ? 'Auto' : option.label);
                chip.connect('chosen', () => {
                    if (!this._syncingMenu) this._activateRange(instrument.id, control.id, option.id);
                });
                gridRow.add_child(chip);
                row.options.set(option.id, chip);
            });
        }

        const hintText = instrument.offline
            ? 'Reconnect instrument to change range'
            : !active
                ? 'Select this function first'
                : '';
        row.hint.visible = Boolean(hintText);
        if (hintText) row.hint.set_text(hintText);

        for (const option of control.options) {
            const chip = row.options.get(option.id);
            if (!chip) continue;
            chip.label.set_text(option.automatic ? 'Auto' : option.label);
            chip.sensitive = !busy && !instrument.offline && active;
            const isPendingOption = pending?.control === control.id && pending?.range === option.id;
            this._syncingMenu = true;
            chip.setToggleState(option.id === selected, isPendingOption);
            this._syncingMenu = false;
        }
    }

    _renderChannelRanges(channel, menu, instrument, controls, settings, busy) {
        const ids = new Set(controls.map(control => control.id));
        for (const [id, row] of channel.rangeMenus) {
            if (!ids.has(id)) {
                row.section.destroy();
                channel.rangeMenus.delete(id);
            }
        }
        for (const control of controls) {
            const key = `${instrument.id}\0${control.id}`;
            let row = channel.rangeMenus.get(control.id);
            if (!row) {
                const section = new PopupMenu.PopupMenuSection();
                const header = new RangeHeaderItem();
                const trayItem = new PopupMenu.PopupBaseMenuItem({
                    reactive: false,
                    can_focus: false,
                    style_class: 'gate-range-tray-item',
                });
                trayItem.visible = false;
                const trayBox = makeVBox({style_class: 'gate-range-tray', x_expand: true});
                const hint = new St.Label({text: '', style_class: 'gate-range-hint', visible: false});
                const gridBox = makeVBox({style_class: 'gate-range-tray-grid', x_expand: true});
                gridBox.set_style('spacing: 5px;');
                trayBox.add_child(hint);
                trayBox.add_child(gridBox);
                trayItem.add_child(trayBox);
                section.addMenuItem(header);
                section.addMenuItem(trayItem);
                menu.addMenuItem(section);

                row = {
                    section,
                    item: header,
                    trayItem,
                    hint,
                    gridBox,
                    options: new Map(),
                    optionSignature: '',
                    isOpen: () => this._expandedRanges.has(key),
                    setOpen: open => {
                        if (open) this._expandedRanges.add(key);
                        else this._expandedRanges.delete(key);
                        trayItem.visible = open;
                    },
                };
                header.connect('sticky-activate', () => {
                    row.setOpen(!row.isOpen());
                    if (this._lastState) this._render(this._lastState);
                });
                channel.rangeMenus.set(control.id, row);
            }
            const open = this._expandedRanges.has(key);
            row.trayItem.visible = open;
            const {selected, pending, pillText} = this._rangeSummary(instrument, control, settings);
            const cleanLabel = stripChannelPrefix(control.label, channel.id, null);
            row.item.update(cleanLabel, `${pillText} ${open ? '▴' : '▾'}`, open);
            this._populateRangeTray(row, instrument, control, selected, pending, true, busy);
        }
    }

    _renderFunctionRanges(fnRow, instrument, controls, settings, busy) {
        const ids = new Set(controls.map(control => control.id));
        for (const [id, row] of fnRow.rangeMenus) {
            if (!ids.has(id)) {
                row.trayItem.destroy();
                fnRow.rangeMenus.delete(id);
            }
        }
        if (!controls.length) {
            fnRow.item.updateRangePill({visible: false});
            return;
        }
        for (const control of controls) {
            const key = `${instrument.id}\0${control.id}`;
            let row = fnRow.rangeMenus.get(control.id);
            if (!row) {
                const trayItem = new PopupMenu.PopupBaseMenuItem({
                    reactive: false,
                    can_focus: false,
                    style_class: 'gate-range-tray-item',
                });
                trayItem.visible = false;
                const trayBox = makeVBox({style_class: 'gate-range-tray', x_expand: true});
                const hint = new St.Label({text: '', style_class: 'gate-range-hint', visible: false});
                const gridBox = makeVBox({x_expand: true});
                gridBox.set_style('spacing: 5px;');
                trayBox.add_child(hint);
                trayBox.add_child(gridBox);
                trayItem.add_child(trayBox);
                fnRow.rangeSection.addMenuItem(trayItem);

                row = {
                    item: fnRow.item.rangeButton,
                    trayItem,
                    hint,
                    gridBox,
                    options: new Map(),
                    optionSignature: '',
                    isOpen: () => this._expandedRanges.has(key),
                    setOpen: open => {
                        if (open) this._expandedRanges.add(key);
                        else this._expandedRanges.delete(key);
                        trayItem.visible = open;
                    },
                };
                fnRow.rangeMenus.set(control.id, row);
            }
            const channel = control.instrument_channel ?? 'primary';
            const current = instrument.current_functions?.[channel] ??
                (channel === 'primary' ? instrument.current_function : null);
            const active = !control.function || current === control.function;
            const open = this._expandedRanges.has(key);
            row.trayItem.visible = open;

            const {selected, pending, pillText} = this._rangeSummary(instrument, control, settings);
            const shortPill = pillText.replace(' · default', '');
            if (control === controls[0]) {
                fnRow.item.updateRangePill({
                    visible: true,
                    text: `${shortPill} ${open ? '▴' : '▾'}`,
                    open,
                    active: active && !instrument.offline,
                });
            }
            this._populateRangeTray(row, instrument, control, selected, pending, active, busy);
        }
    }

    _triggerScan() {
        if (!this._lastState || this._scanning) return;
        this._selectionError = null;
        this._scanning = true;
        const request = GLib.uuid_string_random();
        this._scanRequest = request;
        this._render(this._lastState);
        this._sendCommand({action: 'scan', request}, error => {
            if (this._scanRequest !== request) return;
            if (error) {
                this._scanRequest = null;
                this._scanning = false;
                this._selectionError = `Scan failed: ${error.message}`;
                if (this._lastState) this._render(this._lastState);
            } else {
                this._refresh();
            }
        });
    }

    _clearAllSelections() {
        if (!this._lastState) return;
        this._selectionError = null;
        const instruments = this._allInstruments(this._lastState);
        for (const device of instruments) {
            if (this._pendingSelections.has(device.id) || this._pendingRanges.has(device.id)) continue;
            const selected = this._selectionFor(this._lastState, device);
            if (selected.size === 0) continue;
            const request = GLib.uuid_string_random();
            this._pendingSelections.set(device.id, {request, functions: []});
            this._sendCommand({action: 'display_measurements', instrument: device.id, functions: [], request}, error => {
                if (this._pendingSelections.get(device.id)?.request !== request) return;
                if (error) {
                    this._pendingSelections.delete(device.id);
                    this._selectionError = `Could not clear measurements: ${error.message}`;
                    if (this._lastState) this._render(this._lastState);
                } else {
                    this._refresh();
                }
            });
        }
        this._render(this._lastState);
    }

    _activateRange(instrument, control, range) {
        if (!this._lastState || this._pendingSelections.has(instrument) || this._pendingRanges.has(instrument)) return;
        this._selectionError = null;
        const request = GLib.uuid_string_random();
        this._pendingRanges.set(instrument, {control, range, request});
        this._render(this._lastState);
        this._sendCommand({action: 'select_range', instrument, control, range, request}, error => {
            if (this._pendingRanges.get(instrument)?.request !== request) return;
            if (error) {
                this._pendingRanges.delete(instrument);
                this._selectionError = `Could not update range: ${error.message}`;
                if (this._lastState) this._render(this._lastState);
            } else {
                this._refresh();
            }
        });
    }

    _activateFunction(instrument, fn) {
        if (!this._lastState || this._pendingSelections.has(instrument) || this._pendingRanges.has(instrument)) return;
        this._selectionError = null;
        const device = this._allInstruments(this._lastState).find(item => item.id === instrument);
        if (!device) return;
        const functions = this._functions(device);
        const selected = this._selectionFor(this._lastState, device);
        const enabling = !selected.has(fn.id);
        if (selected.has(fn.id)) {
            selected.delete(fn.id);
        } else {
            const group = functionGroup(fn);
            if (group) {
                for (const other of functions) {
                    if (functionGroup(other) === group) selected.delete(other.id);
                }
            }
            selected.add(fn.id);
        }
        const request = GLib.uuid_string_random();
        const chosen = functions.filter(item => selected.has(item.id)).map(item => item.id);
        const settings = this._lastState.instrument_profiles?.[instrument]?.settings ?? device.settings ?? {};
        const ranges = {};
        if (enabling) {
            for (const control of device.range_controls ?? []) {
                if ((control.instrument_channel ?? 'primary') !== (fn.instrument_channel ?? 'primary') ||
                    (control.function && control.function !== fn.id)) continue;
                const automatic = control.options.find(option => option.automatic);
                if (automatic && !Object.hasOwn(settings.ranges ?? {}, control.id)) ranges[control.id] = automatic.id;
            }
        }
        this._pendingSelections.set(instrument, {request, functions: chosen});
        this._render(this._lastState);
        this._sendCommand({
            action: 'display_measurements',
            instrument,
            functions: chosen,
            request,
            ...(Object.keys(ranges).length ? {ranges} : {}),
        }, error => {
            if (this._pendingSelections.get(instrument)?.request !== request) return;
            if (error) {
                this._pendingSelections.delete(instrument);
                this._selectionError = `Could not update measurements: ${error.message}`;
                if (this._lastState) this._render(this._lastState);
            } else {
                this._refresh();
            }
        });
    }

    _sendCommand(payload, done) {
        const cancellable = this._cancellable;
        Gio.DBus.session.call(BUS, PATH, BUS, 'Command',
            new GLib.Variant('(s)', [JSON.stringify(payload)]), new GLib.VariantType('(s)'),
            Gio.DBusCallFlags.NO_AUTO_START, 1500, cancellable, (connection, result) => {
                if (this._cancellable !== cancellable || !this._button) return;
                try {
                    connection.call_finish(result);
                    done(null);
                } catch (error) {
                    done(error);
                }
            });
    }

    _offline() {
        this._lastState = null;
        this._pendingSelections.clear();
        this._pendingRanges.clear();
        this._scanning = false;
        this._scanRequest = null;

        this._setDotTone(this._panelDot, 'offline');
        this._setDotTone(this._headerDot, 'offline');
        this._recBadge.visible = false;
        this._staleBadge.visible = false;
        this._moreBadge.visible = false;
        for (const chip of this._panelChips.values()) chip.box.destroy();
        this._panelChips.clear();
        this._label.visible = true;
        this._label.set_text('GATE · offline');
        this._panelText = 'GATE · offline';
        this._button.accessible_name = this._panelText;
        this._detailsLabel.set_text('Service offline · Start the GATE acquisition service');
        this._bannerItem.visible = false;
        this._scanBtn.reactive = false;
        this._scanBtn.can_focus = false;
        this._clearBtn.visible = false;

        for (const device of this._devices.values()) {
            if (device.outputItem) device.outputItem.sensitive = false;
            for (const row of device.functions.values()) {
                row.item.update({
                    label: row.item.label.text,
                    valueText: 'offline',
                    valueTone: 'muted',
                    activeHardware: false,
                    checked: row.item.state,
                    inactive: true,
                });
                row.item.sensitive = false;
            }
            for (const owner of [...device.channels.values(), ...device.functions.values()]) {
                for (const row of owner.rangeMenus.values()) {
                    for (const chip of row.options.values()) chip.sensitive = false;
                }
            }
        }
    }

    _refresh() {
        if (this._paused) return;
        if (this._pending) {
            this._refreshAgain = true;
            return;
        }
        this._refreshAgain = false;
        this._pending = true;
        const cancellable = this._cancellable;
        Gio.DBus.session.call(BUS, PATH, BUS, this._monitor ? 'Monitor' : 'Snapshot', null,
            new GLib.VariantType('(s)'), Gio.DBusCallFlags.NO_AUTO_START,
            1500, cancellable, (connection, result) => {
                // A cancelled request from an earlier enable() must not mutate
                // a subsequently enabled instance's menu or pending state.
                if (this._cancellable !== cancellable) return;
                this._pending = false;
                if (!this._button) return;
                try {
                    this._render(JSON.parse(connection.call_finish(result).deepUnpack()[0]));
                    this._lastRefresh = GLib.get_monotonic_time();
                } catch (error) {
                    this._monitor = false;
                    this._offline();
                }
                if (this._refreshAgain) this._refresh();
            });
    }

    disable() {
        this._quitDialog?.destroy();
        this._quitDialog = null;
        if (this._watch) Gio.bus_unwatch_name(this._watch);
        this._watch = null;
        if (this._changedId) Gio.DBus.session.signal_unsubscribe(this._changedId);
        this._changedId = null;
        if (this._timer) GLib.source_remove(this._timer);
        this._timer = null;
        this._cancellable?.cancel();
        this._cancellable = null;
        this._button?.destroy();
        this._button = null;
        this._deviceSection = null;
        this._liveSection = null;
        this._offlineSection = null;
        this._devices = null;
        this._panelChips = null;
        this._lastState = null;
        this._pendingSelections = null;
        this._pendingRanges = null;
        this._expandedDevices = null;
        this._collapsedChannels = null;
        this._expandedRanges = null;
    }
}
