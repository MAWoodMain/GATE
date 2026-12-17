"""Structured GTK experiment designer, independent of physical instruments."""
import copy
import re
import uuid
import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gtk
from gate.experiments import BUCK_CONVERTER, validate_definition
from gate.procedures import test_spec, load_template
from gate.test_builder import TestBuilder
from gate.desktop import column, illustration, inset, pill, short_label, step_buttons
from gate.experiment_diagram import WiringBoard, COLORS, starter_image, test_symbol

CAPABILITIES = {
    'measure.temperature': 'Temperature measurements',
    'capture.waveform': 'Waveform capture',
    'measure.scalar': 'Capture current instrument readings',
    'source.dc_voltage': 'Variable DC voltage source',
    'sink.dc_current': 'DC current load',
    'measure.dc_voltage': 'DC voltage measurement',
    'measure.dc_current': 'DC current measurement',
}

CAP_BADGES = {
    'source.dc_voltage': ('Source V', 'warn'),
    'sink.dc_current': ('Sink I', 'warn'),
    'measure.dc_voltage': ('Measure V', 'blue'),
    'measure.dc_current': ('Measure I', 'blue'),
    'measure.scalar': ('Scalar', 'teal'),
    'capture.waveform': ('Waveform', 'violet'),
    'measure.temperature': ('Temp', 'teal'),
}

PRESETS = {
    'meter': ('Meter', 'multimeter', 'Scalar V / I / Ω', ['measure.scalar'], ['positive', 'negative'], False),
    'supply': ('DC supply', 'power_supply', 'Source V + V / I', ['source.dc_voltage', 'measure.dc_voltage', 'measure.dc_current'], ['positive', 'negative'], False),
    'load': ('DC load', 'other', 'Sink I + V / I', ['sink.dc_current', 'measure.dc_voltage', 'measure.dc_current'], ['positive', 'negative'], False),
    'scope': ('Scope', 'oscilloscope', 'Waveform capture', ['capture.waveform'], [], True),
    'thermal': ('Probe', 'multimeter', 'Temperature probe', ['measure.temperature'], [], True),
}

DUT_TERMINAL_PRESETS = (
    ('Signal / Ground', 'Signal, Ground'),
    ('+ / −', 'IN_+, IN_-'),
    ('IN± / OUT±', 'IN_+, IN_-, OUT_+, OUT_-'),
    ('V+ / V− / GND', 'V_+, V_-, GND'),
)


def identifier(text):
    value = re.sub(r'[^a-z0-9]+', '_', text.strip().lower()).strip('_')
    if not value or not value[0].isalpha() or len(value) > 64:
        raise ValueError('Use names starting with a letter, up to 64 letters, numbers or spaces.')
    return value


def terminal_labels(text, optional=False):
    """Keep the typed label for the diagram and a schema-safe ID for wiring."""
    labels = {}
    if optional and not text.strip():
        return labels
    for part in text.split(','):
        label = part.strip()
        if not label:
            raise ValueError('Enter a name for each terminal between commas.')
        # Expand polarity at the edges before slugging. Keep internal hyphens
        # as word separators, e.g. sense-high still means sense_high.
        value = re.sub(r'^[+\-−]|[+\-−]$', lambda m: ' positive ' if m[0] == '+' else ' negative ', label)
        key = identifier(value)
        if key in labels:
            raise ValueError(f'“{labels[key]}” and “{label}” both identify “{key}”. Use distinct terminal names.')
        labels[key] = label
    return labels


def terminals(text, optional=False):
    return list(terminal_labels(text, optional))


def infer_test_kind(spec):
    if not isinstance(spec, dict):
        return 'capture'
    if not spec.get('axes'):
        return 'capture'
    label = (spec.get('label') or '').lower()
    if 'efficiency' in label:
        return 'efficiency'
    if 'current' in label or 'load' in label:
        return 'maximum_output_current'
    return 'sweep'


def infer_role_art(capabilities, identity=''):
    caps = set(capabilities or ())
    if 'source.dc_voltage' in caps:
        return 'power_supply'
    if 'capture.waveform' in caps:
        return 'oscilloscope'
    if 'sink.dc_current' in caps:
        return 'other'
    if 'measure.scalar' in caps or 'measure.temperature' in caps or 'measure.dc_voltage' in caps:
        return 'multimeter'
    preset = PRESETS.get((identity or '').split('_')[0])
    return preset[1] if preset else 'other'


class EndpointError(ValueError):
    def __init__(self, message, step):
        super().__init__(message)
        self.step = step


class ExperimentEditor(Gtk.Dialog):
    def __init__(self, owner, existing=None, duplicate=False):
        editing = existing is not None and not duplicate
        title = 'Edit experiment' if editing else ('Duplicate experiment' if duplicate else 'New experiment')
        super().__init__(title=title, transient_for=owner, modal=True,
                         default_width=980, default_height=760, use_header_bar=True)
        self.add_css_class('gate-dialog')
        self.add_css_class('creator')
        self.owner = owner
        self.editing = editing
        self.saving = self.refreshing = False
        self.identity = existing['id'] if editing else 'experiment_' + uuid.uuid4().hex
        self.roles, self.wires, self.tests = [], [], []
        self.board = None
        self.add_button('Cancel', Gtk.ResponseType.CANCEL)
        save_label = 'Save changes' if editing else ('Create copy' if duplicate else 'Create experiment')
        self.save_button = owner.button(save_label, lambda: self.response(Gtk.ResponseType.ACCEPT))
        self.save_button.add_css_class('suggested-action')
        self.save_button.set_visible(False)
        self.connect('response', self.respond)
        self.connect('close-request', lambda *_: self.saving)
        root = self.get_content_area()
        inset(root, 12, 24)
        self.tabs = Gtk.Notebook(vexpand=True, scrollable=True)
        root.append(self.tabs)

        # ── Step 1: Setup ────────────────────────────────────────────────
        self.general = self.page(
            'Setup',
            'Edit experiment details' if editing else 'What are you testing?',
            'Update the experiment metadata and DUT terminals.' if editing else 'Start from scratch or customise a wired example.',
        )
        self.starters = {}
        choices = Gtk.Box(spacing=12, homogeneous=True)
        if not existing:
            self.general.append(choices)
        for kind, title_text, detail in [('blank', 'Blank setup', 'Choose your own equipment'),
                                         ('capture', 'Meter capture', '1 meter  ·  2 wires  ·  1 test'),
                                         ('converter', 'Buck converter', 'Supply & load  ·  2 sweeps')]:
            card = column(spacing=6)
            card.append(starter_image(kind))
            card.append(owner.label(title_text, 'section-title'))
            card.append(owner.label(detail, 'gate-caption'))
            button = Gtk.Button(child=card, css_classes=['starter'])
            button.update_property([Gtk.AccessibleProperty.LABEL], [title_text])
            button.connect('clicked', lambda _, key=kind: self.choose_starter(key))
            choices.append(button)
            self.starters[kind] = button
        self.mark_starter('blank')

        setup = column(spacing=12, css_classes=['gate-surface', 'form-card'])
        self.general.append(setup)
        self.name = self.field(setup, 'Experiment name', 'e.g. Sensor output stability')
        self.description = self.field(setup, 'Purpose (required)', 'What do you want to find out?')
        line = Gtk.Box(spacing=16, homogeneous=True)
        setup.append(line)
        left, right = column(spacing=8), column(spacing=8)
        line.append(left)
        line.append(right)
        self.dut_name = self.field(left, 'Device under test', 'e.g. Sensor board')
        self.dut_terminals = self.field(right, 'Terminals on the device', 'e.g. Signal, Ground')

        # Quick terminal preset chips + live parsed terminal feedback.
        preset_bar = Gtk.Box(spacing=6)
        for label_text, preset_val in DUT_TERMINAL_PRESETS:
            btn = Gtk.Button(label=label_text, css_classes=['chip-preset'])
            btn.connect('clicked', lambda _, v=preset_val: self.dut_terminals.set_text(v))
            preset_bar.append(btn)
        right.append(preset_bar)
        self.dut_terminal_preview = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
            max_children_per_line=8, column_spacing=6, row_spacing=4,
        )
        right.append(self.dut_terminal_preview)
        self.dut_terminals.connect('changed', lambda *_: self.update_terminal_preview(self.dut_terminals, self.dut_terminal_preview, False))
        self.update_terminal_preview(self.dut_terminals, self.dut_terminal_preview, False)

        # ── Step 2: Equipment ────────────────────────────────────────────
        self.equipment = self.page(
            'Equipment',
            'Build your bench',
            'Add a functional role for each instrument. Actual hardware is bound when you run the experiment.',
        )
        shelf = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=2,
                            max_children_per_line=5, homogeneous=True, column_spacing=8, row_spacing=8)
        self.equipment.append(shelf)
        self.presets = {}
        for key, (title_text, art, subtitle_text, *_) in PRESETS.items():
            tile = column(spacing=6, halign=Gtk.Align.CENTER)
            tile.append(Gtk.Image(paintable=illustration(art), pixel_size=36))
            tile.append(Gtk.Label(label='+ ' + title_text, css_classes=['device-title']))
            tile.append(Gtk.Label(label=subtitle_text, css_classes=['gate-caption']))
            button = Gtk.Button(child=tile, css_classes=['starter'])
            button.connect('clicked', lambda _, key=key: self.add_preset(key))
            button.update_property([Gtk.AccessibleProperty.LABEL], ['Add ' + title_text])
            self.presets[key] = button
            shelf.append(button)
        self.role_box = column(spacing=10)
        self.equipment.append(self.role_box)
        add_role_btn = owner.button('+ Add custom role', self.add_role)
        add_role_btn.set_halign(Gtk.Align.START)
        self.equipment.append(add_role_btn)

        # ── Step 3: Wiring ───────────────────────────────────────────────
        self.wiring = self.page(
            'Wiring',
            'Connect the terminals',
            'Click a terminal on the left or right, then click its destination to draw a wire. Click a wired terminal again to branch.',
        )
        self.diagram = column()
        self.wiring.append(self.diagram)
        bar = Gtk.Box(spacing=8)
        self.wiring.append(bar)
        conn_title = owner.label('Connections', 'section-title')
        conn_title.set_hexpand(True)
        bar.append(conn_title)
        self.auto_wire_btn = owner.button('Auto-wire', self.auto_wire)
        self.auto_wire_btn.set_tooltip_text('Connect matching equipment and DUT terminals automatically')
        bar.append(self.auto_wire_btn)
        self.clear_wires_btn = owner.button('Clear all', self.clear_wires)
        bar.append(self.clear_wires_btn)
        self.add_picker = owner.button('Add with pickers', self.add_wire)
        bar.append(self.add_picker)
        self.wire_box = column(spacing=6)
        self.wiring.append(self.wire_box)

        # ── Step 4: Tests ────────────────────────────────────────────────
        self.test_page = self.page(
            'Tests',
            'Plan your test sequence',
            'Add a template or open the visual Builder to configure sweeps, measurements, formulas, checks and charts.',
        )
        templates = Gtk.Box(homogeneous=True, spacing=10)
        self.template_buttons = {}
        for kind, title_text, caption in [('capture', 'Capture', 'Record live readings over time'),
                                          ('efficiency', 'Efficiency', 'Sweep input voltage & load current'),
                                          ('maximum_output_current', 'Maximum current', 'Step load to find dropout limit')]:
            tile = column(spacing=6)
            symbol = test_symbol(kind)
            symbol.set_halign(Gtk.Align.START)
            tile.append(symbol)
            tile.append(owner.label('+ ' + title_text, 'device-title'))
            tile.append(owner.label(caption, 'gate-caption'))
            button = Gtk.Button(child=tile, css_classes=['starter'])
            button.update_property([Gtk.AccessibleProperty.LABEL], ['Add ' + title_text])
            button.connect('clicked', lambda _, key=kind: self.add_template(key))
            self.template_buttons[kind] = button
            templates.append(button)
        self.test_page.append(templates)
        self.test_page.append(owner.label('Test sequence', 'section-title'))
        self.test_box = column(spacing=10)
        self.test_page.append(self.test_box)
        add_custom_btn = owner.button('+ Add custom test…', self.add_test)
        add_custom_btn.set_halign(Gtk.Align.START)
        self.test_page.append(add_custom_btn)

        # ── Step 5: Review ───────────────────────────────────────────────
        self.review = self.page(
            'Review',
            'Review experiment blueprint',
            'Saving stores this experiment definition only. It never connects instruments or enables outputs.',
        )
        self.review_content = column(spacing=14)
        self.review.append(self.review_content)

        self.error = owner.label('', 'gate-error-banner')
        self.error.set_visible(False)
        self.error.set_margin_top(6)
        self.error.set_margin_bottom(4)
        root.append(self.error)
        self.steps = step_buttons(self.tabs, ('Setup', 'Equipment', 'Wiring', 'Tests', 'Review'))
        self.steps.append(self.save_button)
        root.append(self.steps)
        self.tabs.connect('switch-page', self.switch_page)

        if existing is not None:
            self.load_definition(existing, duplicate=duplicate)
        else:
            self.add_role()
            self.add_test('Capture')

    def update_terminal_preview(self, entry, container, optional):
        while container.get_first_child():
            container.remove(container.get_first_child())
        text = entry.get_text()
        if not text.strip():
            container.append(self.owner.label(
                'Optional observer — terminals not required.' if optional else 'Separate terminal names with commas, e.g. IN_+, IN_-, OUT_+, OUT_-.',
                'gate-caption',
            ))
            return
        try:
            parsed = terminal_labels(text, optional)
            for label_text in parsed.values():
                container.append(pill(label_text, 'teal'))
        except ValueError as exc:
            container.append(pill(str(exc), 'warn'))

    def page(self, title, heading, subtitle):
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        box = inset(column(spacing=16), 18, 6)
        intro = column(spacing=4)
        intro.append(self.owner.label(heading, 'settings-title'))
        intro.append(self.owner.label(subtitle, 'dim-label'))
        box.append(intro)
        scroll.set_child(box)
        self.tabs.append_page(scroll, Gtk.Label(label=f'{self.tabs.get_n_pages() + 1}  {title}'))
        self.tabs.get_page(scroll).set_property('tab-expand', True)
        return box

    def mark_starter(self, kind):
        self.starter = kind
        for key, button in self.starters.items():
            if key == kind:
                button.add_css_class('chosen')
            else:
                button.remove_css_class('chosen')

    def choose_starter(self, kind):
        if kind == self.starter:
            return
        fields = (self.name, self.description, self.dut_name, self.dut_terminals)
        if (any(field.get_text() for field in fields) or self.wires or len(self.roles) != 1 or
                len(self.tests) != 1 or not self.pristine_role(self.roles[0]) or self.tests[0]['edited']):
            dialog = Gtk.MessageDialog(
                transient_for=self, modal=True, text='Replace the current draft?',
                secondary_text='Changing the starting setup replaces the fields, equipment, wiring and tests in this draft.',
            )
            dialog.add_button('Keep draft', Gtk.ResponseType.CANCEL)
            dialog.add_button('Replace draft', Gtk.ResponseType.ACCEPT)
            dialog.set_default_response(Gtk.ResponseType.CANCEL)

            def reply(dialog, response):
                dialog.destroy()
                if response == Gtk.ResponseType.ACCEPT:
                    self.load_example(kind)

            dialog.connect('response', reply)
            dialog.present()
        else:
            self.load_example(kind)

    @staticmethod
    def pristine_role(role):
        return (not any(role[key].get_text() for key in ('name', 'terminals', 'extra')) and
                not role['optional'].get_active() and role['key'].get_text() == role['id'] and
                not any(check.get_active() for check in role['checks'].values()))

    def add_preset(self, kind):
        title, _, _, caps, pins, optional = PRESETS[kind]
        if len(self.roles) == 1 and self.pristine_role(self.roles[0]):
            self.role_box.remove(self.roles.pop()['box'])
        identity = self.unique_role(kind)
        name = title if identity == kind else title + ' ' + identity.split('_')[-1]
        self.add_role(dict(name=name, capabilities=caps, terminals=pins, optional=optional), identity)

    def unique_role(self, base):
        taken = {role['key'].get_text().strip() for role in self.roles}
        taken.update(pin.split('.')[0] for pair in self.pairs() for pin in pair if pin)
        index = 2
        name = base
        while name in taken:
            name = f'{base}_{index}'
            index += 1
        return name

    def field(self, box, title, placeholder='', value=''):
        box.append(self.owner.label(title, 'device-title'))
        entry = Gtk.Entry(placeholder_text=placeholder, text=value, hexpand=True)
        entry.update_property([Gtk.AccessibleProperty.LABEL], [title])
        box.append(entry)
        return entry

    def card(self, parent, collection, title, icon_widget):
        box = column(spacing=4, css_classes=['gate-surface', 'form-card'])
        parent.append(box)
        item = {'box': box}
        collection.append(item)
        header = Gtk.Box(spacing=12)
        box.append(header)
        item['icon_slot'] = Gtk.Box(valign=Gtk.Align.CENTER)
        item['icon_slot'].append(icon_widget)
        header.append(item['icon_slot'])
        text = column(hexpand=True, spacing=4, valign=Gtk.Align.CENTER)
        item['title'] = short_label(title, css_classes=['device-title'])
        item['summary'] = short_label(css_classes=['gate-caption'])
        item['badges'] = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
            max_children_per_line=8, column_spacing=6, row_spacing=4,
        )
        text.append(item['title'])
        text.append(item['summary'])
        text.append(item['badges'])
        header.append(text)
        body = column(spacing=10, visible=False, margin_top=12)
        box.append(body)
        item['body'] = body
        edit = Gtk.ToggleButton(label='Edit', valign=Gtk.Align.CENTER)

        def toggle(button):
            body.set_visible(button.get_active())
            button.set_label('Done' if button.get_active() else 'Edit')

        edit.connect('toggled', toggle)
        item['edit'] = edit
        header.append(edit)

        def remove():
            parent.remove(box)
            collection.remove(item)

        item['remove'] = self.owner.icon_button('user-trash-symbolic', 'Remove', remove)
        item['remove'].add_css_class('flat')
        header.append(item['remove'])
        return item

    def _set_badges(self, container, specs):
        while container.get_first_child():
            container.remove(container.get_first_child())
        for text, tone in specs:
            container.append(pill(text, tone))
        container.set_visible(bool(specs))

    def add_role(self, definition=None, identity=None):
        definition = definition or {}
        identity = identity or self.unique_role('equipment')
        art = infer_role_art(definition.get('capabilities', ()), identity)
        item = self.card(self.role_box, self.roles, 'Custom role', Gtk.Image(paintable=illustration(art), pixel_size=38))
        body = item['body']
        item['id'] = identity
        item['name'] = self.field(body, 'Role name', 'e.g. Input supply', definition.get('name', ''))
        item['terminals'] = self.field(
            body, 'Terminals', 'e.g. Positive, Negative',
            ', '.join(value.replace('_', ' ') for value in definition.get('terminals', [])),
        )
        term_preview = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
            max_children_per_line=8, column_spacing=6, row_spacing=4,
        )
        body.append(term_preview)
        item['optional'] = Gtk.CheckButton(label='Optional observation equipment', active=definition.get('optional', False))
        body.append(item['optional'])
        body.append(self.owner.label('Required functions', 'device-title'))
        checks = Gtk.Grid(column_spacing=18, row_spacing=6)
        body.append(checks)
        item['checks'] = {}
        for index, (capability, label_text) in enumerate(CAPABILITIES.items()):
            check = Gtk.CheckButton(label=label_text, active=capability in definition.get('capabilities', []))
            checks.attach(check, index % 2, index // 2, 1, 1)
            item['checks'][capability] = check
        advanced = Gtk.Expander(label='Role identifier and additional functions')
        body.append(advanced)
        extra = column(spacing=8, margin_top=8)
        advanced.set_child(extra)
        item['key'] = self.field(extra, 'Role identifier for test JSON', 'e.g. supply', item['id'])
        item['extra'] = self.field(
            extra, 'Other required functions', 'Comma-separated capability names',
            ', '.join(cap for cap in definition.get('capabilities', []) if cap not in CAPABILITIES),
        )

        def update(*_):
            opt = item['optional'].get_active()
            item['title'].set_text((item['name'].get_text() or 'Custom role') + ('  ·  Optional' if opt else ''))
            active_caps = [key for key, check in item['checks'].items() if check.get_active()]
            extra_text = item['extra'].get_text().strip()
            caps_labels = [CAPABILITIES[k] for k in active_caps]
            if extra_text:
                caps_labels.append(extra_text)
            summary = '  ·  '.join(caps_labels) or 'Choose the functions you need'
            item['summary'].set_text(summary)
            item['summary'].set_tooltip_text(summary)

            # Update adaptive icon based on chosen capabilities.
            new_art = infer_role_art(active_caps, item['key'].get_text().strip() or identity)
            while item['icon_slot'].get_first_child():
                item['icon_slot'].remove(item['icon_slot'].get_first_child())
            item['icon_slot'].append(Gtk.Image(paintable=illustration(new_art), pixel_size=38))

            # Render concise capability & terminal badges on the card header.
            badges = [CAP_BADGES[k] for k in active_caps if k in CAP_BADGES]
            try:
                t_labels = list(terminal_labels(item['terminals'].get_text(), opt).values())
                if t_labels:
                    badges.append((f"{len(t_labels)} pin{'s' if len(t_labels) != 1 else ''}: {', '.join(t_labels[:3])}" + ('…' if len(t_labels) > 3 else ''), 'muted'))
                elif opt:
                    badges.append(('No wiring needed', 'muted'))
            except ValueError:
                badges.append(('Check terminals', 'warn'))
            if opt:
                badges.append(('Optional', 'muted'))
            self._set_badges(item['badges'], badges)
            self.update_terminal_preview(item['terminals'], term_preview, opt)

        for field_key in ('name', 'terminals', 'extra', 'key'):
            item[field_key].connect('changed', update)
        for check in [item['optional'], *item['checks'].values()]:
            check.connect('toggled', update)
        update()
        item['edit'].set_active(not definition)
        return item

    def endpoints(self):
        entries = []
        components = [('dut', self.dut_name, self.dut_terminals, False)] + [
            (role['key'].get_text().strip(), role['name'], role['terminals'], role['optional'].get_active()) for role in self.roles]
        if len({entry[0] for entry in components}) != len(components):
            raise EndpointError('Use distinct equipment identifiers and reserve dut for the device under test.', 1)
        for identity, name, field, optional in components:
            step = 0 if identity == 'dut' else 1
            title = name.get_text().strip()
            if not title or not identity:
                raise EndpointError('Name the device under test.' if not step else
                                    'Give each equipment role a name and identifier.', step)
            if not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', identity):
                raise EndpointError('Check the role identifier for ' + title +
                                    '. Start with a lowercase letter and use lowercase letters, digits or underscores.', step)
            try:
                labels = terminal_labels(field.get_text(), optional)
            except ValueError as exc:
                raise EndpointError(f'{title} · {exc}', step) from exc
            for terminal, label_text in labels.items():
                entries.append((identity + '.' + terminal, title + ' · ' + label_text))
        return entries

    def refresh_wires(self):
        endpoints = self.endpoints()
        self.refreshing = True
        try:
            for wire in self.wires:
                for side in ('from', 'to'):
                    picker = wire[side]
                    chosen = picker.get_active_id()
                    picker.remove_all()
                    for key, label_text in endpoints:
                        picker.append(key, label_text)
                    if chosen:
                        picker.set_active_id(chosen)
        finally:
            self.refreshing = False
        return endpoints

    def pairs(self):
        return [(wire['from'].get_active_id(), wire['to'].get_active_id()) for wire in self.wires]

    def clear_wires(self):
        for wire in list(self.wires):
            self.wire_box.remove(wire['box'])
        self.wires.clear()
        self.update_board()

    def auto_wire(self):
        """Connect unconnected equipment pins to matching DUT terminals when unambiguous."""
        try:
            choices = self.endpoints()
        except ValueError as exc:
            self.show_error(str(exc))
            return
        used = {pin for pair in self.pairs() for pin in pair if pin}
        eq_pins = [key for key, _ in choices if not key.startswith('dut.') and key not in used]
        dut_pins = [key for key, _ in choices if key.startswith('dut.') and key not in used]
        if not eq_pins or not dut_pins:
            self.show_error('All available terminals are already connected.')
            return

        def polarity(pin):
            term = pin.split('.', 1)[1]
            if any(tok in term for tok in ('positive', 'plus', 'high', 'signal', 'v_pos')):
                return '+'
            if any(tok in term for tok in ('negative', 'minus', 'low', 'ground', 'gnd', 'v_neg')):
                return '-'
            return ''

        def side_hint(pin):
            role, term = pin.split('.', 1)
            combined = role + ' ' + term
            if any(tok in combined for tok in ('supply', 'source', 'input', 'in_')):
                return 'in'
            if any(tok in combined for tok in ('load', 'sink', 'output', 'out_')):
                return 'out'
            return ''

        added = 0
        remaining_dut = list(dut_pins)
        for eq in eq_pins:
            ep, eh = polarity(eq), side_hint(eq)
            candidates = [d for d in remaining_dut if (not ep or polarity(d) == ep) and (not eh or not side_hint(d) or side_hint(d) == eh)]
            if not candidates and ep:
                candidates = [d for d in remaining_dut if polarity(d) == ep]
            if len(candidates) == 1:
                target = candidates[0]
                remaining_dut.remove(target)
                self.add_wire((eq, target))
                added += 1
        if not added:
            self.show_error('No unambiguous terminal matches found — click two terminals on the board to wire them.')
        else:
            self.show_error('')

    def switch_page(self, notebook, page, number):
        self.show_error('')
        self.save_button.set_visible(number == 4)
        if number == 2:
            self.clear_diagram()
            try:
                choices = self.refresh_wires()
                self.board = WiringBoard(choices, self.pairs(), self.connect_pins)
                self.diagram.append(self.board)
                self.update_board()
            except EndpointError as exc:
                self.show_issue(self.diagram, str(exc), exc.step)
            ok = self.board is not None
            self.wire_box.set_sensitive(ok)
            self.add_picker.set_sensitive(ok)
            self.auto_wire_btn.set_sensitive(ok)
            self.clear_wires_btn.set_sensitive(ok)
        if number == 3:
            for test in self.tests:
                self.sync_roles(test)
                self._refresh_test_card(test)
        if number == 4:
            self.save_button.set_sensitive(True)
            self.show_review()

    def clear_diagram(self):
        while self.diagram.get_first_child():
            self.diagram.remove(self.diagram.get_first_child())
        self.board = None

    def show_issue(self, parent, message, step):
        warning = column(spacing=10, css_classes=['gate-issue-card'])
        warning.append(self.owner.label('Needs attention', 'section-title'))
        warning.append(self.owner.label(message))
        label_text = ('Setup', 'Equipment', 'Wiring', 'Tests')[step]
        btn = self.owner.button('Return to ' + label_text, lambda: self.tabs.set_current_page(step))
        btn.set_halign(Gtk.Align.START)
        warning.append(btn)
        parent.append(warning)

    def connect_pins(self, first, second):
        if (first, second) in self.pairs() or (second, first) in self.pairs():
            self.show_error('These terminals are already connected.')
            return
        self.show_error('')
        self.add_wire((first, second))

    def update_board(self, *_):
        if self.refreshing or not self.board:
            return
        self.show_error('')
        self.board.update_pairs(self.pairs())
        self.clear_wires_btn.set_sensitive(bool(self.wires))
        for i, wire in enumerate(self.wires):
            a, b = wire['from'].get_active_id(), wire['to'].get_active_id()
            valid = a and b and a != b
            color = COLORS[i % len(COLORS)] if valid else '#f59e0b'
            wire['badge'].set_markup(f'<span foreground="{color}">●</span>  <b>{i + 1:02d}</b>')
            wire['box'].set_tooltip_text(None if valid else 'Choose both terminals again')

    def add_wire(self, endpoints=None):
        try:
            choices = self.endpoints()
        except ValueError as exc:
            self.show_error('Complete the DUT and equipment terminal names first. ' + str(exc))
            return
        box = Gtk.Box(spacing=10, css_classes=['wire-row'])
        self.wire_box.append(box)
        item = {'box': box, 'badge': Gtk.Label(valign=Gtk.Align.CENTER)}
        self.wires.append(item)
        box.append(item['badge'])
        for index, side in enumerate(('from', 'to')):
            if index:
                box.append(Gtk.Image.new_from_icon_name('go-next-symbolic'))
            picker = Gtk.ComboBoxText(hexpand=True)
            picker.update_property([Gtk.AccessibleProperty.LABEL], ['Connection ' + side])
            for key, label_text in choices:
                picker.append(key, label_text)
            if endpoints:
                picker.set_active_id(endpoints[index])
            box.append(picker)
            item[side] = picker
            picker.connect('changed', self.update_board)

        def remove():
            self.wire_box.remove(box)
            self.wires.remove(item)
            self.update_board()

        item['remove'] = self.owner.icon_button('user-trash-symbolic', 'Remove wire', remove)
        item['remove'].add_css_class('flat')
        box.append(item['remove'])
        self.update_board()
        return item

    def show_review(self):
        while self.review_content.get_first_child():
            self.review_content.remove(self.review_content.get_first_child())
        step = 0
        try:
            if not all(field.get_text().strip() for field in (self.name, self.description, self.dut_name)):
                raise ValueError('Enter an experiment name, a purpose and the device under test.')
            terminals(self.dut_terminals.get_text())
            step = 1
            endpoints = self.refresh_wires()
            if not self.roles or any(not role['extra'].get_text().strip() and not any(
                    check.get_active() for check in role['checks'].values()) for role in self.roles):
                raise ValueError('Add equipment and choose at least one function for each role.')
            step = 2
            used = set()
            for index, (a, b) in enumerate(self.pairs(), 1):
                if not a or not b or a == b:
                    raise ValueError(f'Choose two different terminals for wire {index}.')
                used.update((a, b))
            missing = [label_text for key, label_text in endpoints if key not in used]
            if missing:
                raise ValueError('Connect the remaining terminals · ' + ', '.join(missing))
            step = 3
            definition = self.definition()
        except ValueError as exc:
            self.save_button.set_sensitive(False)
            self.show_issue(self.review_content, str(exc), exc.step if isinstance(exc, EndpointError) else step)
            return

        # Executive blueprint header card.
        intro = column(spacing=10, css_classes=['gate-surface', 'form-card'])
        top_row = Gtk.Box(spacing=10)
        title_lbl = self.owner.label(definition['name'], 'section-title')
        title_lbl.set_hexpand(True)
        top_row.append(title_lbl)
        top_row.append(pill('Ready to save' if self.editing else 'Ready to create', 'good'))
        intro.append(top_row)
        intro.append(self.owner.label(definition['description'], 'dim-label'))

        req_roles = [r for r in definition['roles'].values() if not r.get('optional')]
        opt_roles = [r for r in definition['roles'].values() if r.get('optional')]
        stats = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=2,
                            max_children_per_line=6, column_spacing=8, row_spacing=6)
        stats.append(pill(f"DUT: {definition['dut']['name']}", 'teal'))
        stats.append(pill(f"{len(req_roles)} required role{'s' if len(req_roles) != 1 else ''}", 'blue'))
        if opt_roles:
            stats.append(pill(f"{len(opt_roles)} optional observer{'s' if len(opt_roles) != 1 else ''}", 'muted'))
        stats.append(pill(f"{len(definition['connections'])} wire{'s' if len(definition['connections']) != 1 else ''}", 'good'))
        stats.append(pill(f"{len(definition['tests'])} test{'s' if len(definition['tests']) != 1 else ''}", 'violet'))
        intro.append(stats)
        self.review_content.append(intro)

        self.review_content.append(WiringBoard(self.endpoints(), self.pairs()))
        if opt_roles:
            self.review_content.append(self.owner.label(
                'Optional observation equipment  ·  ' + ', '.join(r['name'] for r in opt_roles), 'dim-label'))

        self.review_content.append(self.owner.label('Test sequence', 'section-title'))
        for name, spec in definition['tests'].items():
            card = column(spacing=8, css_classes=['gate-surface', 'form-card'])
            row = Gtk.Box(spacing=12)
            row.append(test_symbol(infer_test_kind(spec)))
            text = column(spacing=3, hexpand=True)
            text.append(self.owner.label(name.replace('_', ' ').capitalize(), 'device-title'))
            text.append(self.owner.label(spec['description'], 'dim-label'))
            row.append(text)
            outputs = [definition['roles'][key]['name'] for key in spec['outputs']]
            row.append(pill('Controls outputs: ' + ', '.join(outputs) if outputs else 'Measurement only',
                            'warn' if outputs else 'good'))
            card.append(row)
            meta = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
                               max_children_per_line=6, column_spacing=6, row_spacing=4)
            if spec.get('axes'):
                meta.append(pill(f"{len(spec['axes'])} sweep{'s' if len(spec['axes']) != 1 else ''}", 'violet'))
            meta.append(pill(f"{len(spec.get('measurements', {}))} measurement{'s' if len(spec.get('measurements', {})) != 1 else ''}", 'blue'))
            if spec.get('plots'):
                meta.append(pill(f"{len(spec['plots'])} chart{'s' if len(spec['plots']) != 1 else ''}", 'teal'))
            card.append(meta)
            self.review_content.append(card)

    def sync_roles(self, item):
        roles = item['builder'].roles
        roles.clear()
        for role in self.roles:
            key = role['key'].get_text().strip()
            roles[key] = dict(name=role['name'].get_text().strip() or key,
                              capabilities=[k for k, check in role['checks'].items() if check.get_active()])
        item['builder'].update_suggestions()

    def _refresh_test_card(self, item):
        try:
            spec = item['builder'].get_spec()
        except ValueError as exc:
            item['summary'].set_text(str(exc))
            self._set_badges(item['badges'], [('JSON needs loading', 'warn')])
            return
        item['summary'].set_text(spec.get('label') or 'Custom test')
        while item['icon_slot'].get_first_child():
            item['icon_slot'].remove(item['icon_slot'].get_first_child())
        item['icon_slot'].append(test_symbol(infer_test_kind(spec)))
        badges = []
        axes = spec.get('axes', [])
        if axes:
            badges.append((f"{len(axes)} sweep{'s' if len(axes) != 1 else ''}", 'violet'))
        meas = len(spec.get('measurements', {}))
        if meas:
            badges.append((f"{meas} measurement{'s' if meas != 1 else ''}", 'blue'))
        elif spec.get('acquisition', {}).get('capture_all'):
            badges.append(('All readings', 'teal'))
        plots = len(spec.get('plots', []))
        if plots:
            badges.append((f"{plots} chart{'s' if plots != 1 else ''}", 'teal'))
        if spec.get('outputs'):
            badges.append(('Controls outputs', 'warn'))
        else:
            badges.append(('Read-only', 'good'))
        self._set_badges(item['badges'], badges)

    def open_builder(self, item):
        self.sync_roles(item)
        item['edited'] = True
        dialog = Gtk.Dialog(
            title=(item['name'].get_text() or 'Test') + ' · Test Builder',
            transient_for=self, default_width=980, default_height=760,
            modal=True, use_header_bar=True, css_classes=['gate-dialog'],
        )
        done_btn = dialog.add_button('Done', Gtk.ResponseType.CLOSE)
        done_btn.add_css_class('suggested-action')
        content = dialog.get_content_area()
        content.append(item['builder'])

        def closed(*_):
            content.remove(item['builder'])
            dialog.destroy()
            self._refresh_test_card(item)

        dialog.connect('response', closed)
        dialog.present()
        return dialog

    def add_template(self, kind):
        roles = {role['key'].get_text().strip(): {
            'capabilities': [key for key, check in role['checks'].items() if check.get_active()]
        } for role in self.roles}
        try:
            spec = load_template(kind, roles)
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.show_error('')
        base = kind.replace('_', ' ').capitalize()
        name = base
        names = {test['name'].get_text().strip().casefold() for test in self.tests}
        suffix = 2
        while name.casefold() in names:
            name = f'{base} {suffix}'
            suffix += 1
        self.add_test(name, spec['description'], spec)

    def move_test(self, item, delta):
        idx = self.tests.index(item)
        target = idx + delta
        if 0 <= target < len(self.tests):
            self.tests.pop(idx)
            self.tests.insert(target, item)
            self.test_box.reorder_child_after(item['box'], self.tests[target - 1]['box'] if target else None)

    def add_test(self, name='', description='', spec=None):
        initial_spec = spec or load_template('capture')
        item = self.card(self.test_box, self.tests, name or 'New test', test_symbol(infer_test_kind(initial_spec)))
        item['edited'] = False
        item['name'] = self.field(item['body'], 'Test name', 'e.g. Efficiency sweep', name)
        item['body'].append(self.owner.label('Description', 'device-title'))
        item['description'] = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            top_margin=8, bottom_margin=8, left_margin=8, right_margin=8,
        )
        item['description'].get_buffer().set_text(description)
        item['description'].update_property([Gtk.AccessibleProperty.LABEL], ['Test procedure'])
        scroll = Gtk.ScrolledWindow(min_content_height=76)
        scroll.add_css_class('frame')
        scroll.set_child(item['description'])
        item['body'].append(scroll)
        item['builder'] = TestBuilder(
            initial_spec,
            {role['key'].get_text().strip(): {'name': role['name'].get_text()} for role in self.roles},
        )
        item['specification'] = item['builder'].raw
        item['name'].connect('changed', lambda field: item['title'].set_text(field.get_text() or 'New test'))

        header = item['box'].get_first_child()
        up_btn = self.owner.icon_button('go-up-symbolic', 'Move test earlier', lambda: self.move_test(item, -1))
        down_btn = self.owner.icon_button('go-down-symbolic', 'Move test later', lambda: self.move_test(item, 1))
        up_btn.add_css_class('flat')
        down_btn.add_css_class('flat')
        header.insert_child_after(up_btn, item['edit'].get_prev_sibling())
        header.insert_child_after(down_btn, up_btn)

        build = self.owner.button('Builder…', lambda: self.open_builder(item))
        header.insert_child_after(build, item['edit'])
        item['build'] = build
        item['edit'].set_active(not name)
        self._refresh_test_card(item)

        def changed(*_):
            item['edited'] = True

        item['description'].get_buffer().connect('changed', changed)
        item['name'].connect('changed', changed)
        return item

    def load_definition(self, definition, duplicate=False):
        example = copy.deepcopy(definition)
        self.clear_diagram()
        for collection, parent in ((self.roles, self.role_box), (self.wires, self.wire_box), (self.tests, self.test_box)):
            for item in collection:
                parent.remove(item['box'])
            collection.clear()
        self.name.set_text((example['name'] + ' (copy)') if duplicate else example['name'])
        self.description.set_text(example['description'])
        self.dut_name.set_text(example['dut']['name'])
        self.dut_terminals.set_text(', '.join(value.replace('_', ' ') for value in example['dut']['terminals']))
        for identity, role in example['roles'].items():
            self.add_role(role, identity)
        for wire in example['connections']:
            self.add_wire(wire)
        for name in example['tests']:
            spec = test_spec(example, name)
            self.add_test(name.replace('_', ' ').capitalize(), spec['description'], spec)
        self.show_error('')

    def load_example(self, kind='converter'):
        self.mark_starter(kind)
        self.clear_diagram()
        if kind == 'blank':
            for collection, parent in ((self.roles, self.role_box), (self.wires, self.wire_box), (self.tests, self.test_box)):
                for item in collection:
                    parent.remove(item['box'])
                collection.clear()
            for entry in (self.name, self.description, self.dut_name, self.dut_terminals):
                entry.set_text('')
            self.add_role()
            self.add_test('Capture')
            self.show_error('')
            return
        example = copy.deepcopy(BUCK_CONVERTER)
        if kind == 'capture':
            example = dict(
                name='Meter capture', description='Record readings over time.',
                dut=dict(name='Device under test', terminals=['signal', 'ground']),
                roles={'meter': dict(name='Meter', capabilities=['measure.scalar'], terminals=['positive', 'negative'])},
                connections=[['meter.positive', 'dut.signal'], ['meter.negative', 'dut.ground']],
                tests={'capture': load_template('capture')},
            )
        self.load_definition(example)

    def definition(self):
        self.refresh_wires()
        roles, tests = {}, {}
        for role in self.roles:
            capabilities = [key for key, check in role['checks'].items() if check.get_active()]
            capabilities += [item.strip() for item in role['extra'].get_text().split(',') if item.strip()]
            role_id = role['key'].get_text().strip()
            if role_id in roles:
                raise ValueError('Choose distinct role identifiers')
            roles[role_id] = dict(
                name=role['name'].get_text().strip(), capabilities=capabilities,
                terminals=terminals(role['terminals'].get_text(), role['optional'].get_active()),
            )
            if role['optional'].get_active():
                roles[role_id]['optional'] = True
        for test in self.tests:
            key = identifier(test['name'].get_text())
            if key in tests:
                raise ValueError('Choose distinct test names.')
            buffer = test['description'].get_buffer()
            description = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False).strip()
            specification = test['builder'].get_spec()
            if description:
                specification['description'] = description
            tests[key] = specification
        return validate_definition(dict(
            id=self.identity, name=self.name.get_text().strip(),
            description=self.description.get_text().strip(),
            dut=dict(name=self.dut_name.get_text().strip(), terminals=terminals(self.dut_terminals.get_text())),
            roles=roles, connections=[[wire['from'].get_active_id(), wire['to'].get_active_id()] for wire in self.wires],
            tests=tests,
        ))

    def show_error(self, text):
        self.error.set_text(text)
        self.error.set_visible(bool(text))

    def respond(self, dialog, response):
        if self.saving:
            return
        if response != Gtk.ResponseType.ACCEPT:
            self.destroy()
            return
        try:
            definition = self.definition()
            if not self.owner.online:
                raise ValueError('Start the background service in Service & API before creating an experiment.')
            if not self.owner.experiments_supported:
                raise ValueError('The running background service does not support experiments. Use Restart in Service & API to load the updated service, then try Create again.')
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.saving = True
        self.steps.set_sensitive(False)
        self.tabs.set_sensitive(False)
        self.save_button.set_sensitive(False)
        self.get_widget_for_response(Gtk.ResponseType.CANCEL).set_sensitive(False)
        self.show_error('Saving…')

        def completed(result):
            self.saving = False
            if result['state'] == 'succeeded':
                row = self.owner.experiment_rows.get(self.identity)
                if row:
                    self.owner.navigation.select_row(row)
                self.destroy()
            else:
                self.steps.set_sensitive(True)
                self.tabs.set_sensitive(True)
                self.save_button.set_sensitive(True)
                self.get_widget_for_response(Gtk.ResponseType.CANCEL).set_sensitive(True)
                error = result.get('error', 'Unable to save experiment.')
                if error == 'Unknown action':
                    error = 'The running background service does not support experiments. Use Restart in Service & API to load the updated service, then try Create again.'
                self.show_error(error)

        self.owner.command('save_experiment', experiment=definition, on_complete=completed)
