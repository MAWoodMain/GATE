"""Schema-backed GTK forms for execution and result presentation settings."""
import ast
import copy
import json
import math
import re
from pathlib import Path

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gtk, Gdk, GLib, Pango
from gate.desktop import CSS as DESKTOP_CSS
from gate.experiment_diagram import chart_preview_texture
from gate.expressions import Expression, RESERVED
from gate.secondary_capture import waveform_columns
from gate.test_spec import (
    BASE_METRICS,
    evaluate_number,
    expand_axes,
    identifier,
    parameter_values,
    role_capability_names,
    role_capability_specs,
    role_capability_values,
    validate_test,
)

_CSS_LOADED = False

SCHEMA = json.loads((Path(__file__).parent / 'templates/test-v1.schema.json').read_text())
EXPRESSION_SCHEMA = SCHEMA['$defs']['expression']
PRESENTATION = {'plots', 'table', 'notes'}


def resolve(schema):
    if '$ref' in schema:
        return SCHEMA['$defs'][schema['$ref'].rsplit('/', 1)[1]]
    return schema


def is_expression_schema(raw_schema):
    if not isinstance(raw_schema, dict):
        return False
    return raw_schema.get('$ref') == '#/$defs/expression' or resolve(raw_schema) == EXPRESSION_SCHEMA


def is_plain_literal(text):
    text = text.strip()
    if not text:
        return True
    try:
        value = json.loads(text)
    except ValueError:
        return False
    return value is None or isinstance(value, (int, float, bool))


def extract_expression_names(value):
    """Return referenced variable / role.property names in a value without raising."""
    if not isinstance(value, str) or not value.strip():
        return set()
    try:
        tree = ast.parse(value, mode='eval').body
    except (SyntaxError, RecursionError):
        return set()
    nodes = list(ast.walk(tree))
    attr_owners = set()
    referenced = set()
    for node in nodes:
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            attr_owners.add(id(node.value))
            referenced.add(f'{node.value.id}.{node.attr}')
    callees = {id(node.func) for node in nodes if isinstance(node, ast.Call)}
    for node in nodes:
        if isinstance(node, ast.Name):
            if id(node) in attr_owners or id(node) in callees or node.id in RESERVED:
                continue
            referenced.add(node.id)
    return referenced


def slugify_identifier(text, fallback='input_value'):
    cleaned = re.sub(r'[^a-z0-9]+', '_', (text or '').strip().lower()).strip('_')
    if not cleaned or not cleaned[0].isalpha():
        cleaned = 'p_' + cleaned if cleaned else fallback
    cleaned = cleaned[:64]
    if cleaned in RESERVED:
        cleaned = (cleaned + '_value')[:64]
    return cleaned


def initial(schema):
    schema = resolve(schema)
    if 'const' in schema:
        return schema['const']
    if 'enum' in schema:
        return schema['enum'][0]
    if 'anyOf' in schema and any(option.get('type') == 'null' for option in schema['anyOf']):
        return None
    kind = schema.get('type')
    if kind == 'object':
        return {key: initial(schema['properties'][key]) for key in schema.get('required', [])}
    if kind == 'array':
        return []
    if kind in ('number', 'integer'):
        return schema.get('minimum', 0)
    if kind == 'boolean':
        return False
    return ''


TITLES = {
    'kind': 'Style', 'title': 'Chart title', 'columns': 'Choose columns', 'stage': 'When to check', 'stop_when': 'End the test early',
    'reduce': 'Group results', 'label': 'Display name', 'unit': 'Units', 'id': 'Formula name',
    'role': 'Equipment', 'control': 'Setting', 'before_point': 'Before each point',
    'derived': 'Calculated results', 'outputs': 'Enabled equipment',
    'limits': 'Operating limits', 'settle_s': 'Wait before measuring (s)',
    'samples': 'Readings per point', 'repeat': 'Capture points',
    'capture_all': 'Include all instrument readings', 'on_invalid': 'Missing readings',
    'aggregate': 'Calculate using', 'required': 'Stop if unavailable',
    'data': 'Dataset', 'x': 'Horizontal axis', 'y': 'Vertical axis',
    'series': 'Separate curves by', 'x_scale': 'Horizontal scale', 'y_scale': 'Vertical scale',
    'x_label': 'Horizontal axis label', 'y_label': 'Vertical axis label',
    'quantity': 'Measurement', 'channel': 'Instrument channel',
    'start': 'From', 'stop': 'To', 'step': 'Increment', 'default': 'Starting value',
    'min': 'Minimum', 'max': 'Maximum', 'type': 'Value type',
}
CHOICES = {'record': 'Keep unavailable readings', 'fail': 'Stop the test',
           'point': 'Averaged point readings', 'sample_mean': 'Each reading, then average',
           'points': 'Measured points', 'summary': 'Grouped results', 'secondary': 'Secondary observations',
           'number': 'Decimal number', 'integer': 'Whole number',
           'line': 'Line chart', 'scatter': 'Scatter plot', 'linear': 'Linear', 'log': 'Logarithmic'}
SINGULAR = {'parameters': 'parameter', 'axes': 'sweep', 'measurements': 'measurement',
            'derived': 'calculation', 'checks': 'condition', 'plots': 'chart',
            'setup': 'setup action', 'before_point': 'action', 'outputs': 'equipment role',
            'limits': 'equipment limit', 'notes': 'note', 'columns': 'column',
            'secondary_measurements': 'observation', 'waveforms': 'waveform capture'}
FORMULA_HELPERS = (
    ('min', 'Smallest of', 'min(a, b)', 'Pick the lower of two values, e.g. min(60, supply.max_voltage)'),
    ('max', 'Largest of', 'max(a, b)', 'Pick the higher of two values, e.g. max(0.5, load.min_current)'),
    ('coalesce', 'Fallback', 'coalesce(a, b)', 'Use the first value that is available'),
    ('abs', 'Absolute', 'abs(x)', 'Magnitude without sign'),
    ('if', 'Condition', 'a if c else b', 'Choose between two values based on a condition'),
)


def caption(name):
    return TITLES.get(name, name.replace('_', ' ').capitalize())


def label(text, css=None):
    widget = Gtk.Label(label=text, xalign=0, wrap=True,
                       wrap_mode=Pango.WrapMode.WORD_CHAR)
    if hasattr(widget, 'set_natural_wrap_mode'):
        widget.set_natural_wrap_mode(Gtk.NaturalWrapMode.NONE)
    if css:
        widget.add_css_class(css)
    return widget


def direct_children(widget):
    child = widget.get_first_child()
    while child:
        yield child
        child = child.get_next_sibling()


class FormValue(Gtk.Box):
    """A recursive form; serialization preserves omitted options and JSON types."""
    def __init__(self, schema, value, name='', roles=(), builder=None, path=(), parent_form=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.raw_schema = schema
        self.schema = schema = resolve(schema)
        self.original_value = copy.deepcopy(value)
        self.roles = roles
        self.builder = builder
        self.path = path
        self.parent_form = parent_form
        self.row_key_entry = None
        self.children = {}
        self.rows = []
        self.row_summaries = {}
        self.name = name
        self.kind = schema.get('type')
        self.is_expression = is_expression_schema(self.raw_schema)
        if self.kind == 'object' and not isinstance(value, dict):
            raise ValueError((name or 'Object') + ' must be an object')
        if self.kind == 'array' and not isinstance(value, list):
            raise ValueError((name or 'Collection') + ' must be an array')
        if 'anyOf' in schema and any(option.get('type') == 'object' for option in schema['anyOf']):
            self.kind = 'nullable_object'
            self.enabled = Gtk.CheckButton(label='Configure', active=value is not None)
            self.append(self.enabled)
            option = next(option for option in schema['anyOf'] if option.get('type') == 'object')
            self.nested = FormValue(option, value if value is not None else initial(option),
                                    roles=roles, builder=builder, path=path, parent_form=self)
            self.append(self.nested)
            self.nested.set_sensitive(value is not None)
            self.enabled.connect('toggled', lambda button: self.nested.set_sensitive(button.get_active()))
        elif self.kind == 'object' and 'properties' in schema:
            optional = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            for key, child_schema in schema['properties'].items():
                required = key in schema.get('required', [])
                resolved = resolve(child_schema)
                complex_field = resolved.get('type') in ('object', 'array')
                expr_field = is_expression_schema(child_schema)
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if complex_field else Gtk.Orientation.HORIZONTAL,
                              spacing=12)
                heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                if complex_field:
                    heading.set_hexpand(True)
                    heading.set_valign(Gtk.Align.START)
                else:
                    heading.set_size_request(155, -1)
                    if expr_field:
                        heading.set_valign(Gtk.Align.START)
                        heading.set_margin_top(8)
                    else:
                        heading.set_valign(Gtk.Align.CENTER)
                if required:
                    heading.append(label(caption(key)))
                    toggle = None
                else:
                    toggle = Gtk.CheckButton(label=caption(key), active=key in value)
                    heading.append(toggle)
                box.append(heading)
                field = FormValue(child_schema, value[key] if key in value else initial(child_schema),
                                  key, roles, builder=builder, path=path + (key,), parent_form=self)
                field.set_hexpand(True)
                if toggle:
                    field.set_visible(toggle.get_active())
                    toggle.connect('toggled', lambda button, field=field: field.set_visible(button.get_active()))
                box.append(field)
                (self if required else optional).append(box)
                self.children[key] = (toggle, field)
            if optional.get_first_child():
                options = Gtk.Expander(label='More options', expanded=False)
                options.set_child(optional)
                self.append(options)
            # Common alternatives are a single choice, rather than independent flags.
            if {'start', 'stop', 'step', 'values'} <= set(self.children):
                self.alternative('Sweep points', [('Evenly spaced', ('start', 'stop', 'step')),
                                                 ('Specific values', ('values',))], 'values' in value)
                self.drive_equipment('role' in value)
            if {'quantity', 'channel'} <= set(self.children):
                self.alternative('Read from', [('Standard measurement', ('quantity',)),
                                             ('Instrument channel', ('channel',))], 'channel' in value)
        elif self.kind in ('object', 'array'):
            self.items = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.append(self.items)
            for key, item in (value.items() if self.kind == 'object' else enumerate(value)):
                self.add_row(item, str(key), expanded=False)
            self.empty = label('No ' + SINGULAR.get(name, 'item') + 's yet.', 'dim-label')
            self.append(self.empty)
            self.empty.set_visible(not self.rows)
            add = Gtk.Button(label='+ Add ' + SINGULAR.get(name, 'item'))
            add.set_halign(Gtk.Align.START)
            add.connect('clicked', lambda *_: self.add_row(self.new_item(), self.new_key()))
            self.append(add)
            self.undo = Gtk.Button(label='Undo removal', halign=Gtk.Align.START, visible=False)
            self.undo.connect('clicked', self.undo_remove)
            self.append(self.undo)
        elif 'enum' in schema:
            self.entry = Gtk.ComboBoxText()
            for option in schema['enum']:
                names = {'sample': 'Each reading', 'point': 'After each point', 'continuous': 'Throughout the test'} if name == 'stage' else CHOICES
                self.entry.append(str(option), names.get(str(option), caption(str(option))))
            self.entry.set_active_id(str(value))
            self.append(self.entry)
        elif name == 'description':
            self.entry = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8, bottom_margin=8, left_margin=8, right_margin=8)
            self.entry.get_buffer().set_text(value)
            scroll = Gtk.ScrolledWindow(min_content_height=100)
            scroll.add_css_class('frame')
            scroll.set_child(self.entry)
            self.append(scroll)
        elif self.kind == 'boolean':
            self.entry = Gtk.Switch(active=value, halign=Gtk.Align.START)
            self.append(self.entry)
        else:
            # Expressions are entered as numbers, true/false/null, or bare formula text.
            self.original = copy.deepcopy(value)
            self.original_text = value if isinstance(value, str) else json.dumps(value)
            self.entry = Gtk.Entry(text=self.original_text, hexpand=True)
            self.entry.set_width_chars(12)
            if name in ('role', 'x', 'y', 'series', 'quantity', 'control', 'column'):
                self.picker = Gtk.ComboBoxText.new_with_entry()
                self.entry = self.picker.get_child()
                self.entry.set_text(self.original_text)
                self.picker.set_hexpand(True)
                self.append(self.picker)
                self.suggest(list(roles) if name == 'role' else ())
            self.entry.update_property([Gtk.AccessibleProperty.LABEL], [caption(name) or 'Value'])
            if self.is_expression:
                self.entry.set_placeholder_text('Number, input, or formula — click fx to insert')
                input_row = Gtk.Box(spacing=6)
                input_row.append(self.entry)
                self.fx_button = Gtk.MenuButton(label='fx',
                    tooltip_text='Use an adjustable input, instrument capability, or formula')
                self.fx_button.add_css_class('fx-button')
                self.fx_popover = Gtk.Popover()
                self.fx_popover.add_css_class('fx-popover')
                self.fx_popover.set_has_arrow(True)
                self.fx_popover.connect('show', self._populate_fx_popover)
                self.fx_button.set_popover(self.fx_popover)
                input_row.append(self.fx_button)
                self.append(input_row)
                self.preview_label = label('', 'fx-preview')
                self.preview_label.set_visible(False)
                self.append(self.preview_label)
                self.entry.connect('changed', self._on_expression_changed)
            else:
                if name == 'role':
                    self.entry.set_tooltip_text('Equipment roles: ' + ', '.join(roles))
                if not hasattr(self, 'picker'):
                    self.append(self.entry)
        if schema.get('description'):
            self.set_tooltip_text(schema['description'])

    def expression_scope(self):
        root = self.path[0] if self.path else ''
        if root in ('axes', 'limits', 'setup', 'acquisition'):
            return 'base'
        if root == 'before_point':
            return 'axes'
        if root == 'waveforms':
            if self.path and self.path[-1] == 'when' and self.parent_form and 'phase' in self.parent_form.children:
                phase_entry = self.parent_form.children['phase'][1].entry
                if phase_entry.get_active_id() == 'settled':
                    return 'measured'
            return 'axes'
        if root in ('derived', 'checks', 'stop_when', 'reduce'):
            return 'full'
        return 'base'

    def inferred_unit(self):
        if not self.path:
            return ''
        root = self.path[0]
        leaf = self.path[-1]
        if root == 'axes':
            owner = self.parent_form
            if owner and 'unit' not in owner.children and owner.parent_form:
                owner = owner.parent_form
            if owner and 'unit' in owner.children:
                return owner.children['unit'][1].entry.get_text().strip()
        if root == 'limits':
            return 'V' if leaf == 'voltage' else 'A' if leaf == 'current' else ''
        if root in ('setup', 'before_point') and self.parent_form and 'control' in self.parent_form.children:
            ctrl = self.parent_form.children['control'][1].entry.get_active_id()
            return 'V' if ctrl == 'voltage' else 'A' if ctrl in ('current', 'current_limit') else ''
        if root == 'acquisition':
            return 's' if leaf == 'settle_s' else ''
        if root == 'waveforms':
            if leaf in ('window_s', 'timeout_s'):
                return 's'
            if leaf == 'points':
                return 'pts'
            owner = self.parent_form
            while owner and 'unit' not in owner.children:
                owner = owner.parent_form
            if owner and 'unit' in owner.children:
                return owner.children['unit'][1].entry.get_text().strip()
        if root in ('derived', 'reduce') and self.parent_form and 'unit' in self.parent_form.children:
            return self.parent_form.children['unit'][1].entry.get_text().strip()
        return ''

    def parameterize_defaults(self):
        """Infer friendly defaults when turning this expression field into an adjustable input."""
        root = self.path[0] if self.path else ''
        leaf = self.path[-1] if self.path else (self.name or 'value')
        unit = self.inferred_unit()
        parent_label = ''
        if self.parent_form:
            owner = self.parent_form
            if 'label' not in owner.children and owner.parent_form and 'label' in owner.parent_form.children:
                owner = owner.parent_form
            if 'label' in owner.children:
                parent_label = owner.children['label'][1].entry.get_text().strip()
            elif owner.row_key_entry is not None:
                role_id = owner.row_key_entry.get_text().strip()
                if isinstance(self.roles, dict) and role_id in self.roles:
                    parent_label = self.roles[role_id].get('name', role_id)
                else:
                    parent_label = role_id
        field_title = caption(leaf) if leaf else 'Value'
        if root == 'axes' and parent_label:
            suffix = {'start': 'start', 'stop': 'stop', 'step': 'step', 'values': 'point'}.get(leaf, field_title.lower())
            display = f'{parent_label} {suffix}'
        elif root == 'limits' and parent_label:
            display = f'{parent_label} {leaf} limit'
        elif root in ('setup', 'before_point') and self.parent_form and 'role' in self.parent_form.children:
            role_id = self.parent_form.children['role'][1].entry.get_text().strip()
            ctrl = self.parent_form.children['control'][1].entry.get_active_id() or 'value'
            role_name = self.roles.get(role_id, {}).get('name', role_id) if isinstance(self.roles, dict) else role_id
            display = f'{role_name} {ctrl.replace("_", " ")}'.strip()
        elif parent_label and leaf in ('level', 'points', 'window_s', 'pretrigger', 'timeout_s'):
            display = f'{parent_label} {field_title.lower()}'
        else:
            display = field_title
        key = slugify_identifier(display, fallback='input_value')
        if self.builder:
            key = self.builder.unique_parameter_key(key)
        integer_field = leaf in ('samples', 'repeat', 'points')
        raw = self.entry.get_text().strip()
        default = 1 if integer_field else 1.0
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, bool) and isinstance(parsed, (int, float)) and math.isfinite(parsed):
                default = int(round(parsed)) if integer_field else float(parsed)
        except ValueError:
            if self.builder:
                state, _ = self.builder.evaluate_expression_preview(raw, self.expression_scope(), unit=unit)
                if state == 'ok':
                    val = self.builder.evaluate_expression_number(raw, self.expression_scope())
                    if val is not None:
                        default = int(round(val)) if integer_field else float(val)
        if integer_field:
            default = max(1, int(default))
            minimum = 1
            maximum = max(100, default * 2)
            step = 1
        else:
            minimum = 0.0 if default >= 0 else float(math.floor(default * 2))
            if default == 0:
                maximum = 100.0
            elif default > 0:
                maximum = float(max(default * 2.0, default + 10.0))
            else:
                maximum = max(0.0, float(abs(default)))
            step = 1.0 if float(default).is_integer() and abs(default) >= 1 else 0.1
        return dict(
            key=key,
            label=display,
            unit=unit,
            default=default,
            min=minimum,
            max=maximum,
            step=step,
            type='integer' if integer_field else 'number',
        )

    def insert_token(self, token):
        text = self.entry.get_text()
        has_sel, start, end = self.entry.get_selection_bounds()
        if has_sel:
            new_text = text[:start] + token + text[end:]
            cursor = start + len(token)
        elif is_plain_literal(text):
            new_text = token
            cursor = len(token)
        else:
            pos = self.entry.get_position()
            new_text = text[:pos] + token + text[pos:]
            cursor = pos + len(token)
        self.entry.set_text(new_text)
        self.entry.set_position(cursor)
        self.entry.grab_focus()

    def wrap_with_function(self, func_name, second_arg=None):
        current = self.entry.get_text().strip()
        has_value = bool(current) and current != 'null'
        if second_arg is not None:
            if has_value:
                new_text = f'{func_name}({current}, {second_arg})'
                self.entry.set_text(new_text)
                self.entry.set_position(len(new_text))
            else:
                new_text = f'{func_name}(0, {second_arg})'
                self.entry.set_text(new_text)
                self.entry.select_region(len(func_name) + 1, len(func_name) + 2)
        elif func_name == 'abs':
            arg = current if has_value else 'x'
            new_text = f'abs({arg})'
            self.entry.set_text(new_text)
            if not has_value:
                self.entry.select_region(4, 5)
            else:
                self.entry.set_position(len(new_text))
        elif func_name == 'if':
            arg = current if has_value else 'a'
            new_text = f'{arg} if cond else 0'
            self.entry.set_text(new_text)
            cond_start = len(arg) + 4
            self.entry.select_region(cond_start, cond_start + 4)
        else:
            if has_value:
                new_text = f'{func_name}({current}, )'
                self.entry.set_text(new_text)
                self.entry.set_position(len(new_text) - 1)
            else:
                new_text = f'{func_name}(a, b)'
                self.entry.set_text(new_text)
                self.entry.select_region(len(func_name) + 1, len(func_name) + 2)
        self.entry.grab_focus()

    def _on_expression_changed(self, *_):
        if self.builder and not getattr(self.builder, '_building', False):
            self.refresh_preview()
            self.builder.refresh_parameter_usage()

    def refresh_preview(self):
        if not self.is_expression or not hasattr(self, 'preview_label'):
            return
        text = self.entry.get_text().strip()
        if is_plain_literal(text):
            self.fx_button.remove_css_class('fx-button-active')
            self.preview_label.set_visible(False)
            return
        self.fx_button.add_css_class('fx-button-active')
        if not self.builder:
            self.preview_label.set_visible(False)
            return
        state, message = self.builder.evaluate_expression_preview(text, self.expression_scope(), unit=self.inferred_unit())
        for cls in ('fx-preview-ok', 'fx-preview-dynamic', 'fx-preview-error'):
            self.preview_label.remove_css_class(cls)
        self.preview_label.add_css_class('fx-preview-' + state)
        self.preview_label.set_text(message)
        self.preview_label.set_visible(bool(message))

    def _populate_fx_popover(self, *_):
        if not self.builder:
            return
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, transition_duration=140)
        picker_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        picker_root.set_size_request(390, -1)

        header = Gtk.Box(spacing=8)
        title_lbl = label('Use Dynamic Value', 'device-title')
        title_lbl.set_hexpand(True)
        header.append(title_lbl)
        create_btn = Gtk.Button(label='+ New input…', css_classes=['fx-create-btn'],
                                tooltip_text='Create a new adjustable input from this field and link it here')
        create_btn.connect('clicked', lambda *_: stack.set_visible_child_name('create'))
        header.append(create_btn)
        picker_root.append(header)

        ctx = self.builder.expression_context()
        scope = self.expression_scope()

        search = Gtk.SearchEntry(placeholder_text='Filter inputs, capabilities, or formulas…')
        picker_root.append(search)

        filter_bar = Gtk.Box(spacing=6)
        active_tab = {'id': 'all'}
        tab_buttons = {}
        tabs = [('all', 'All'), ('inputs', f"Inputs ({len(ctx['parameters'])})")]
        if ctx['cap_specs']:
            tabs.append(('equipment', f"Equipment ({len(ctx['cap_specs'])})"))
        if scope in ('axes', 'measured', 'full') and (ctx['axes'] or scope in ('measured', 'full')):
            tabs.append(('metrics', 'Data'))
        tabs.append(('formulas', 'Formulas'))

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, max_content_height=340,
                                    propagate_natural_height=True)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scroll.set_child(content)

        def pick_token(token):
            self.fx_popover.popdown()
            self.insert_token(token)

        def pick_wrap(func, arg=None):
            self.fx_popover.popdown()
            self.wrap_with_function(func, arg)

        sections = []  # (category, heading_widget, extra_widgets, [(search_blob, widget), ...])

        # 1. Instrument capabilities (shown prominently near the top if user searches or filters)
        # Keep Adjustable inputs first under All, with Equipment directly switchable in 1 click.
        input_items = []
        input_heading = label('Adjustable inputs', 'fx-section-title')
        input_empty = label('No adjustable inputs yet — click + New input… above.', 'gate-caption')
        content.append(input_heading)
        if ctx['parameters']:
            for key, meta in ctx['parameters'].items():
                btn = Gtk.Button(css_classes=['fx-item'])
                row = Gtk.Box(spacing=8)
                left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
                left.append(label(meta.get('label') or key))
                unit = meta.get('unit', '')
                sub = f"Starts at {meta.get('default', '?')}{' ' + unit if unit else ''} · range {meta.get('min', '?')}–{meta.get('max', '?')}"
                left.append(label(sub, 'gate-caption'))
                row.append(left)
                code = Gtk.Label(label=key, css_classes=['fx-code'], valign=Gtk.Align.CENTER)
                row.append(code)
                btn.set_child(row)
                btn.connect('clicked', lambda _, token=key: pick_token(token))
                content.append(btn)
                input_items.append((f"{key} {meta.get('label', '')} {unit}".lower(), btn))
            input_empty.set_visible(False)
        else:
            content.append(input_empty)
        sections.append(('inputs', input_heading, [input_empty] if not ctx['parameters'] else [], input_items))

        # 2. Instrument capabilities
        cap_specs = ctx['cap_specs']
        cap_values = ctx['cap_values']
        if cap_specs:
            cap_heading = label('Instrument capabilities', 'fx-section-title')
            cap_note = label('Values resolve automatically from whichever equipment is bound.', 'gate-caption')
            content.append(cap_heading)
            cap_extras = []
            if not cap_values:
                content.append(cap_note)
                cap_extras.append(cap_note)
            cap_items = []
            for key, (display, unit, _role, prop) in cap_specs.items():
                item_row = Gtk.Box(spacing=6)
                btn = Gtk.Button(css_classes=['fx-item'], hexpand=True)
                inner = Gtk.Box(spacing=8)
                left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
                left.append(label(display))
                code_lbl = Gtk.Label(label=key, xalign=0, css_classes=['fx-code'])
                code_lbl.set_halign(Gtk.Align.START)
                left.append(code_lbl)
                inner.append(left)
                if key in cap_values:
                    val_text = f"{cap_values[key]:g}{' ' + unit if unit else ''}"
                    pill = Gtk.Label(label=val_text, css_classes=['gate-pill', 'gate-pill-good'], valign=Gtk.Align.CENTER)
                else:
                    pill = Gtk.Label(label='from device', css_classes=['gate-pill', 'gate-pill-muted'], valign=Gtk.Align.CENTER)
                inner.append(pill)
                btn.set_child(inner)
                btn.connect('clicked', lambda _, token=key: pick_token(token))
                item_row.append(btn)
                if prop.startswith('max_'):
                    cap_btn = Gtk.Button(label='min(…)', css_classes=['fx-cap-btn'], valign=Gtk.Align.CENTER,
                                         tooltip_text=f'Cap current value at {key} using min(value, {key})')
                    cap_btn.connect('clicked', lambda _, token=key: pick_wrap('min', token))
                    item_row.append(cap_btn)
                elif prop.startswith('min_'):
                    floor_btn = Gtk.Button(label='max(…)', css_classes=['fx-cap-btn'], valign=Gtk.Align.CENTER,
                                           tooltip_text=f'Floor current value at {key} using max(value, {key})')
                    floor_btn.connect('clicked', lambda _, token=key: pick_wrap('max', token))
                    item_row.append(floor_btn)
                content.append(item_row)
                cap_items.append((f"{key} {display} {unit}".lower(), item_row))
            sections.append(('equipment', cap_heading, cap_extras, cap_items))

        # 3. Sweep axes & measurements (when in scope)
        if scope in ('axes', 'measured', 'full'):
            metric_items = []
            if ctx['axes']:
                axes_heading = label('Sweep axes', 'fx-section-title')
                content.append(axes_heading)
                axis_rows = []
                for axis_id, (display, unit) in ctx['axes'].items():
                    btn = Gtk.Button(css_classes=['fx-item'])
                    row = Gtk.Box(spacing=8)
                    lbl = label(display + (f' ({unit})' if unit else ''))
                    lbl.set_hexpand(True)
                    row.append(lbl)
                    row.append(Gtk.Label(label=axis_id, css_classes=['fx-code'], valign=Gtk.Align.CENTER))
                    btn.set_child(row)
                    btn.connect('clicked', lambda _, token=axis_id: pick_token(token))
                    content.append(btn)
                    axis_rows.append((f"{axis_id} {display} {unit}".lower(), btn))
                sections.append(('metrics', axes_heading, [], axis_rows))
            if scope in ('measured', 'full'):
                available_metrics = dict(ctx['measured'])
                if scope == 'full':
                    available_metrics.update(ctx['derived'])
                if available_metrics:
                    meas_heading = label('Measurements & calculations', 'fx-section-title')
                    content.append(meas_heading)
                    for key, (display, unit) in available_metrics.items():
                        btn = Gtk.Button(css_classes=['fx-item'])
                        row = Gtk.Box(spacing=8)
                        lbl = label(display + (f' ({unit})' if unit else ''))
                        lbl.set_hexpand(True)
                        row.append(lbl)
                        row.append(Gtk.Label(label=key, css_classes=['fx-code'], valign=Gtk.Align.CENTER))
                        btn.set_child(row)
                        btn.connect('clicked', lambda _, token=key: pick_token(token))
                        content.append(btn)
                        metric_items.append((f"{key} {display} {unit}".lower(), btn))
                    sections.append(('metrics', meas_heading, [], metric_items))

        # 4. Formula helpers
        helper_heading = label('Formula helpers', 'fx-section-title')
        content.append(helper_heading)
        helper_items = []
        for func_name, title, syntax, tip in FORMULA_HELPERS:
            btn = Gtk.Button(css_classes=['fx-item'], tooltip_text=tip)
            row = Gtk.Box(spacing=8)
            left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
            left.append(label(title))
            left.append(label(tip, 'gate-caption'))
            row.append(left)
            row.append(Gtk.Label(label=syntax, css_classes=['fx-code'], valign=Gtk.Align.CENTER))
            btn.set_child(row)
            btn.connect('clicked', lambda _, fn=func_name: pick_wrap(fn))
            content.append(btn)
            helper_items.append((f"{func_name} {title} {syntax} {tip}".lower(), btn))
        sections.append(('formulas', helper_heading, [], helper_items))

        no_match = label('No matching values.', 'gate-caption')
        no_match.set_visible(False)
        content.append(no_match)

        def apply_filter(*_):
            query = search.get_text().strip().lower()
            tab = active_tab['id']
            any_visible = False
            for cat, heading_widget, extras, items in sections:
                cat_allowed = (tab == 'all' or tab == cat)
                if not items:
                    show_empty = cat_allowed and not query and bool(extras)
                    heading_widget.set_visible(show_empty)
                    for w in extras:
                        w.set_visible(show_empty)
                    any_visible |= show_empty
                    continue
                shown = 0
                for blob, widget in items:
                    match = cat_allowed and (not query or query in blob)
                    widget.set_visible(match)
                    if match:
                        shown += 1
                heading_widget.set_visible(shown > 0)
                for w in extras:
                    w.set_visible(shown > 0)
                any_visible |= shown > 0
            no_match.set_visible(not any_visible)

        def select_tab(tab_id):
            active_tab['id'] = tab_id
            for key, btn in tab_buttons.items():
                if key == tab_id:
                    btn.add_css_class('fx-tab-active')
                else:
                    btn.remove_css_class('fx-tab-active')
            apply_filter()

        for tab_id, tab_label in tabs:
            btn = Gtk.Button(label=tab_label, css_classes=['fx-tab'])
            btn.connect('clicked', lambda _, tid=tab_id: select_tab(tid))
            filter_bar.append(btn)
            tab_buttons[tab_id] = btn
        picker_root.append(filter_bar)
        picker_root.append(scroll)
        search.connect('search-changed', apply_filter)
        select_tab('all')

        # Page 2: Inline "Create Adjustable Input" form
        create_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        create_root.set_size_request(370, -1)
        top_bar = Gtk.Box(spacing=8)
        back_btn = Gtk.Button(label='← Back', css_classes=['flat'])
        back_btn.connect('clicked', lambda *_: stack.set_visible_child_name('picker'))
        top_bar.append(back_btn)
        top_bar.append(label('New Adjustable Input', 'device-title'))
        create_root.append(top_bar)
        create_root.append(label('Creates a reusable input on the Adjustable inputs page and links this field to it.', 'gate-caption'))

        defaults = self.parameterize_defaults()
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        label_entry = Gtk.Entry(text=defaults['label'], hexpand=True)
        key_entry = Gtk.Entry(text=defaults['key'], hexpand=True, css_classes=['gate-mono'])
        unit_entry = Gtk.Entry(text=defaults['unit'], hexpand=True)
        default_entry = Gtk.Entry(text=f"{defaults['default']:g}", hexpand=True)
        min_entry = Gtk.Entry(text=f"{defaults['min']:g}", hexpand=True)
        max_entry = Gtk.Entry(text=f"{defaults['max']:g}", hexpand=True)
        step_entry = Gtk.Entry(text=f"{defaults['step']:g}", hexpand=True)
        int_check = Gtk.CheckButton(label='Whole number only', active=defaults['type'] == 'integer')

        key_edited = {'manual': False}
        def on_label_edited(*_):
            if not key_edited['manual']:
                key_entry.set_text(self.builder.unique_parameter_key(slugify_identifier(label_entry.get_text())))
        def on_key_edited(*_):
            if key_entry.has_focus():
                key_edited['manual'] = True
        label_entry.connect('changed', on_label_edited)
        key_entry.connect('changed', on_key_edited)

        rows_spec = [
            ('Display name', label_entry),
            ('Formula name', key_entry),
            ('Units', unit_entry),
            ('Starting value', default_entry),
            ('Minimum', min_entry),
            ('Maximum', max_entry),
            ('Step', step_entry),
        ]
        for idx, (title_text, widget) in enumerate(rows_spec):
            grid.attach(label(title_text), 0, idx, 1, 1)
            grid.attach(widget, 1, idx, 1, 1)
        create_root.append(grid)
        create_root.append(int_check)

        create_error = label('', 'error')
        create_error.set_visible(False)
        create_root.append(create_error)

        submit_btn = Gtk.Button(label='Create & Use Input', css_classes=['suggested-action'])
        def do_create(*_):
            try:
                is_int = int_check.get_active()
                parse_num = lambda txt, field_name: int(json.loads(txt)) if is_int and isinstance(json.loads(txt), int) and not isinstance(json.loads(txt), bool) else (
                    float(json.loads(txt)) if not is_int and isinstance(json.loads(txt), (int, float)) and not isinstance(json.loads(txt), bool) else
                    (_ for _ in ()).throw(ValueError(f'{field_name} must be a {"whole number" if is_int else "number"}'))
                )
                d_val = parse_num(default_entry.get_text().strip(), 'Starting value')
                lo_val = parse_num(min_entry.get_text().strip(), 'Minimum')
                hi_val = parse_num(max_entry.get_text().strip(), 'Maximum')
                st_val = parse_num(step_entry.get_text().strip(), 'Step')
                self.builder.parameterize_field(
                    self,
                    key=key_entry.get_text().strip(),
                    label_text=label_entry.get_text().strip(),
                    unit=unit_entry.get_text().strip(),
                    default=d_val,
                    minimum=lo_val,
                    maximum=hi_val,
                    step=st_val,
                    value_type='integer' if is_int else 'number',
                )
                self.fx_popover.popdown()
                self.entry.grab_focus()
            except (ValueError, TypeError) as exc:
                create_error.set_text(str(exc))
                create_error.set_visible(True)

        submit_btn.connect('clicked', do_create)
        for entry in (label_entry, key_entry, unit_entry, default_entry, min_entry, max_entry, step_entry):
            entry.connect('activate', do_create)
        create_root.append(submit_btn)

        stack.add_named(picker_root, 'picker')
        stack.add_named(create_root, 'create')
        stack.set_visible_child_name('picker')
        self.fx_popover.set_child(stack)

    def item_schema(self):
        return self.schema.get('items', self.schema.get('additionalProperties', {}))

    def suggest(self, choices):
        if not hasattr(self, 'picker'):
            return
        text = self.picker.get_active_id() or self.entry.get_text()
        self.picker.remove_all()
        entries = choices.items() if isinstance(choices, dict) else ((key, key) for key in choices)
        keys = []
        for key, name in entries:
            self.picker.append(key, name)
            keys.append(key)
        if text in keys:
            self.picker.set_active_id(text)
        else:
            self.entry.set_text(text)

    def alternative(self, title, choices, second):
        bar = Gtk.Box(spacing=12)
        heading = label(title)
        heading.set_size_request(155, -1)
        bar.append(heading)
        picker = Gtk.ComboBoxText(hexpand=True)
        for index, (name, _) in enumerate(choices):
            picker.append(str(index), name)
        bar.append(picker)
        self.prepend(bar)
        def changed(*_):
            selected = picker.get_active()
            for index, (_, keys) in enumerate(choices):
                for key in keys:
                    toggle, field = self.children[key]
                    toggle.set_active(index == selected)
                    box = field.get_parent()
                    if box.get_parent() != self:
                        box.get_parent().remove(box)
                        self.append(box)
                    if toggle.get_visible():
                        toggle.set_visible(False)
                        toggle.get_parent().append(label(caption(key)))
                    box.set_visible(index == selected)
        picker.set_active(int(second))
        changed()
        picker.connect('changed', changed)
        for child in list(direct_children(self)):
            if isinstance(child, Gtk.Expander) and child.get_child() and child.get_child().get_first_child() is None:
                self.remove(child)
        # Choosing a mode retains inactive values for switching back.
        self.mode_picker = picker

    def drive_equipment(self, active):
        enabled = Gtk.CheckButton(label='Apply sweep values to equipment', active=active)
        self.append(enabled)
        for key in ('role', 'control'):
            toggle, field = self.children[key]
            box = field.get_parent()
            box.get_parent().remove(box)
            self.append(box)
            toggle.set_visible(False)
            toggle.get_parent().append(label(caption(key)))
        def changed(*_):
            for key in ('role', 'control'):
                toggle, field = self.children[key]
                toggle.set_active(enabled.get_active())
                field.get_parent().set_visible(enabled.get_active())
            if enabled.get_active() and self.roles:
                field = self.children['role'][1]
                if not field.entry.get_text():
                    field.entry.set_text(next(iter(self.roles)))
        changed()
        enabled.connect('toggled', changed)
        for child in list(direct_children(self)):
            if isinstance(child, Gtk.Expander) and child.get_child() and child.get_child().get_first_child() is None:
                self.remove(child)
        self.drive_toggle = enabled

    def new_key(self):
        if self.kind != 'object':
            return ''
        used = {entry.get_text() for _, entry, _ in self.rows}
        base = SINGULAR.get(self.name, 'item').replace(' ', '_')
        index = 1
        while f'{base}_{index}' in used:
            index += 1
        return f'{base}_{index}'

    def new_item(self):
        value = initial(self.item_schema())
        if not isinstance(value, dict):
            return value
        if 'label' in value:
            value['label'] = 'New ' + SINGULAR.get(self.name, 'item')
        if self.name == 'parameters':
            value.update(default=1, min=0, max=100, step=1)
        elif self.name == 'axes':
            value.update(id='sweep_' + str(len(self.rows) + 1), start=0, stop=10, step=1)
        elif self.name == 'plots':
            value.update(title='New chart', x='elapsed_s', y='')
        if 'role' in value and self.roles:
            value['role'] = next(iter(self.roles))
        if self.name in ('measurements', 'secondary_measurements'):
            value.update(quantity='voltage', unit='V', required=True)
        return value

    def add_row(self, value, key='', expanded=True):
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      margin_top=2, margin_bottom=6)
        row.add_css_class('builder-card')
        header = Gtk.Box(spacing=6)
        row.append(header)
        expander = Gtk.Expander(hexpand=True, expanded=expanded)
        heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        title_row = Gtk.Box(spacing=8)
        title = label('')
        title.add_css_class('heading')
        title_row.append(title)
        pill_style = 'gate-pill-teal' if self.name == 'parameters' else 'gate-pill-muted'
        code_pill = Gtk.Label(label='', css_classes=['gate-pill', pill_style, 'gate-mono'],
                              valign=Gtk.Align.CENTER, visible=False)
        title_row.append(code_pill)
        detail = label('', 'dim-label')
        heading.append(title_row)
        heading.append(detail)
        expander.set_label_widget(heading)
        header.append(expander)
        key_entry = None
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                       margin_top=12, margin_bottom=8, margin_start=12, margin_end=12)
        if self.kind == 'object':
            key_entry = Gtk.Entry(text=key, placeholder_text='Name used in formulas', hexpand=True)
            key_entry.update_property([Gtk.AccessibleProperty.LABEL], ['Formula name'])
            key_row = Gtk.Box(spacing=12)
            key_label = label('Formula name')
            key_label.set_size_request(155, -1)
            key_row.append(key_label)
            key_row.append(key_entry)
            body.append(key_row)
        child_name = 'role' if self.name == 'outputs' else 'column' if self.name == 'columns' else ''
        field = FormValue(self.item_schema(), value, child_name, roles=self.roles,
                          builder=self.builder, path=self.path, parent_form=self)
        field.row_key_entry = key_entry
        item = (row, key_entry, field)
        for icon, tooltip, callback in [('go-up-symbolic', 'Move earlier', lambda *_: self.move(item, -1)),
                                        ('go-down-symbolic', 'Move later', lambda *_: self.move(item, 1)),
                                        ('user-trash-symbolic', 'Remove entry', lambda *_: self.remove_row(item))]:
            button = Gtk.Button.new_from_icon_name(icon)
            button.add_css_class('flat')
            button.set_valign(Gtk.Align.START)
            button.set_tooltip_text(tooltip)
            button.connect('clicked', callback)
            header.append(button)
        body.append(field)
        row.append(body)
        body.set_visible(expanded)
        expander.connect('notify::expanded', lambda widget, *_: body.set_visible(widget.get_expanded()))
        def summary(*_, notify=True):
            if notify and hasattr(self, 'on_edit'):
                self.on_edit()
            try:
                current = field.value()
                if isinstance(current, dict):
                    title.set_text(current.get('title') or current.get('label') or
                                   (key_entry.get_text() if key_entry else caption(self.name)))
                    formula_name = key_entry.get_text().strip() if key_entry else current.get('id', '')
                    show_pill = bool(formula_name) and self.name in ('parameters', 'axes', 'measurements', 'derived', 'secondary_measurements', 'waveforms')
                    code_pill.set_text(formula_name)
                    code_pill.set_visible(show_pill)
                    if self.name == 'plots':
                        names = getattr(self, 'display_names', {})
                        text = f"{caption(current.get('kind', 'line'))} · {names.get(current.get('y'), current.get('y')) or 'Choose a result'} vs {names.get(current.get('x'), current.get('x')) or 'Choose an axis'}"
                    elif self.name == 'parameters':
                        unit = (' ' + current['unit']) if current.get('unit') else ''
                        usage = getattr(self, 'usage_counts', {}).get(formula_name, 0)
                        usage_text = (f'used in {usage} field' + ('' if usage == 1 else 's')
                                      if usage else 'unused — click fx in any field to reference')
                        text = f"Starts at {current['default']}{unit} · range {current['min']}–{current['max']} · {usage_text}"
                    elif self.name == 'axes':
                        unit = (' ' + current['unit']) if current.get('unit') else ''
                        text = (f"{current.get('start', '?')} → {current.get('stop', '?')}{unit}" if 'values' not in current
                                else f"{len(current['values'])} specific points")
                    else:
                        text = ' · '.join(str(current[k]) for k in ('role', 'quantity', 'channel', 'expression', 'control') if k in current)
                    detail.set_text(text)
                    detail.set_visible(bool(text))
                else:
                    code_pill.set_visible(False)
                    title.set_text(str(current) or 'Choose a value')
                    detail.set_visible(False)
            except ValueError:
                title.set_text('Finish this entry')
        def watch(widget):
            if isinstance(widget, Gtk.Entry):
                widget.connect('changed', summary)
            if isinstance(widget, Gtk.ComboBoxText):
                widget.connect('changed', summary)
            child = widget.get_first_child()
            while child:
                watch(child)
                child = child.get_next_sibling()
        watch(body)
        summary()
        self.rows.append(item)
        self.row_summaries[id(item)] = lambda: summary(notify=False)
        self.items.append(row)
        if hasattr(self, 'empty'):
            self.empty.set_visible(False)
        if hasattr(self, 'on_added'):
            self.on_added()
        return field

    def refresh_row_summaries(self):
        for item in self.rows:
            callback = self.row_summaries.get(id(item))
            if callback:
                callback()

    def move(self, item, delta):
        old = self.rows.index(item)
        new = old + delta
        if 0 <= new < len(self.rows):
            self.rows.pop(old)
            self.rows.insert(new, item)
            self.items.reorder_child_after(item[0], self.rows[new - 1][0] if new else None)

    def remove_row(self, item):
        self.removed = (item, self.rows.index(item))
        self.undo.set_visible(True)
        self.items.remove(item[0])
        self.rows.remove(item)
        self.empty.set_visible(not self.rows)
        if hasattr(self, 'on_edit'):
            self.on_edit()

    def undo_remove(self, *_):
        item, index = self.removed
        index = min(index, len(self.rows))
        self.rows.insert(index, item)
        self.items.append(item[0])
        self.items.reorder_child_after(item[0], self.rows[index - 1][0] if index else None)
        self.empty.set_visible(False)
        self.undo.set_visible(False)
        if hasattr(self, 'on_added'):
            self.on_added()

    def value(self):
        if self.kind == 'nullable_object':
            return self.nested.value() if self.enabled.get_active() else None
        if self.children:
            result = {key: value for key, value in self.original_value.items() if key not in self.children}
            result.update({key: field.value() for key, (toggle, field) in self.children.items()
                           if toggle is None or toggle.get_active()})
            return result
        if self.kind == 'array':
            return [field.value() for _, _, field in self.rows]
        if self.kind == 'object':
            result = {}
            for _, entry, field in self.rows:
                key = entry.get_text().strip()
                if not key or key in result:
                    raise ValueError('Provide distinct, nonempty identifiers in ' + (self.name or 'collection'))
                result[key] = field.value()
            return result
        if 'enum' in self.schema:
            selected = self.entry.get_active_id()
            if selected is None:
                raise ValueError('Choose a value for ' + self.name)
            return next(option for option in self.schema['enum'] if str(option) == selected)
        if self.kind == 'boolean':
            return self.entry.get_active()
        if self.name == 'description':
            buffer = self.entry.get_buffer()
            return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        text = (self.picker.get_active_id() or self.entry.get_text()) if hasattr(self, 'picker') else self.entry.get_text()
        if text == self.original_text:
            return copy.deepcopy(self.original)
        if self.kind in ('number', 'integer'):
            try:
                value = json.loads(text)
            except ValueError:
                raise ValueError(self.name + ' must be numeric') from None
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(self.name + ' must be numeric')
            if self.kind == 'integer' and not isinstance(value, int):
                raise ValueError(self.name + ' must be an integer')
            return value
        if 'anyOf' in self.schema:
            try:
                value = json.loads(text)
                if value is None or isinstance(value, (str, int, float, bool)):
                    return value
            except ValueError:
                pass
        return text


class TestBuilder(Gtk.Box):
    def __init__(self, spec, roles=(), devices=None):
        global _CSS_LOADED
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.roles = roles
        self.devices = devices or {}
        self._building = False
        self._refreshing_usage = False
        self.add_css_class('test-builder')
        if not _CSS_LOADED and Gdk.Display.get_default():
            provider = Gtk.CssProvider()
            provider.load_from_data(DESKTOP_CSS)
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            _CSS_LOADED = True
        self.tabs = Gtk.Notebook(vexpand=True)
        self.append(self.tabs)
        self.tabs.connect('switch-page', lambda *_: (self.update_suggestions(), self.refresh_expressions()))
        self.error = Gtk.Label(xalign=0, wrap=True, hexpand=True)
        self.error.add_css_class('error')
        review = Gtk.Box(spacing=12, css_classes=['builder-footer'])
        check = Gtk.Button(label='Check test')
        check.connect('clicked', self.check_test)
        review.append(check)
        review.append(self.error)
        self.append(review)
        self.raw = Gtk.TextView(monospace=True, wrap_mode=Gtk.WrapMode.NONE,
                                top_margin=10, bottom_margin=10, left_margin=12, right_margin=12)
        self.raw.get_buffer().connect('changed', self.raw_changed)
        self.set_spec(spec)

    def raw_changed(self, *_):
        self.raw_dirty = True

    def set_spec(self, spec):
        if not isinstance(spec, dict):
            raise ValueError('A test specification must be a JSON object')
        self._building = True
        try:
            forms = {}
            for title, keys in [('Testing', set(SCHEMA['properties']) - PRESENTATION - {'schema_version'}),
                                ('Output visualization', PRESENTATION)]:
                schema = dict(type='object', properties={key: value for key, value in SCHEMA['properties'].items() if key in keys},
                              required=[key for key in SCHEMA['required'] if key in keys])
                form = FormValue(schema, {key: value for key, value in spec.items() if key in keys},
                                 roles=self.roles, builder=self, path=())
                forms[title] = form
            # Build first so a malformed import leaves the existing form intact.
            self.original = copy.deepcopy(spec)
            if self.raw.get_parent():
                self.raw.get_parent().set_child(None)
            while self.tabs.get_n_pages():
                self.tabs.remove_page(0)
            self.forms = forms
            self.navigation = {}
            self.nav_counts = {}
            for title, form in forms.items():
                content = self.workflow(title, form)
                self.tabs.append_page(content, Gtk.Label(label=title))
            advanced = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            bar_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=['builder-json-bar'])
            bar_wrap.append(label('Load JSON to update the visual forms. Refresh JSON to copy current form edits here.', 'dim-label'))
            bar = Gtk.Box(spacing=8)
            for text, callback in [('Load JSON into builder', self.load_json), ('Refresh JSON from builder', self.refresh_json)]:
                button = Gtk.Button(label=text)
                button.connect('clicked', callback)
                bar.append(button)
            bar_wrap.append(bar)
            advanced.append(bar_wrap)
            scroll = Gtk.ScrolledWindow(min_content_height=300, vexpand=True, css_classes=['builder-json-frame'])
            scroll.set_child(self.raw)
            advanced.append(scroll)
            self.tabs.append_page(advanced, Gtk.Label(label='Advanced JSON'))
            self.raw.get_buffer().set_text(json.dumps(spec, indent=2))
            self.raw_dirty = False
            self.error.set_text('')
        finally:
            self._building = False
        self.update_suggestions()
        self.refresh_expressions()
        self.update_preview()
        self.update_nav_counts()

    def workflow(self, title, form):
        if title == 'Testing':
            steps = [
                ('About this test', 'Give the test a name and describe what you want to learn.', ('label', 'description')),
                ('Adjustable inputs', 'Values you can adjust before each run. Click the fx button beside any sweep, limit, setup, or formula field to reference an input — or parameterize a field directly.', ('parameters',)),
                ('Sweep', 'Choose what changes between measurement points. Click fx beside From, To, or Increment to use adjustable inputs, instrument limits (like supply.max_voltage), or formulas like min(60, supply.max_voltage).', ('axes',)),
                ('Equipment controls', 'Set up the bench, choose which outputs to enable, and declare their operating limits. Click fx on any value or limit to bind it to inputs or driver limits.', ('outputs', 'limits', 'setup', 'before_point')),
                ('Measurements', 'Choose what to read from each equipment role. Adding a measurement does not change an instrument’s front-panel function.', ('measurements', 'acquisition')),
                ('Calculations', 'Turn readings into results with formulas, or combine sweep points into grouped results. Click fx to insert measurements, inputs, or formula helpers.', ('derived', 'reduce')),
                ('Stop conditions', 'Checks stop a test on failure. An early-stop condition ends it successfully when the target is reached.', ('checks', 'stop_when')),
                ('Extra observations', 'Optional temperature readings and waveform captures alongside the main measurements.', ('secondary_measurements', 'waveforms')),
            ]
        else:
            steps = [
                ('Charts', 'Choose the results to plot. These settings are shared by the Results tab and exported reports.', ('plots',)),
                ('Result table', 'Choose the dataset and column order for the default table and CSV export. Full datasets remain available.', ('table',)),
                ('Report notes', 'Add explanations that should accompany the results.', ('notes',)),
            ]
        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        nav = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, valign=Gtk.Align.FILL)
        nav.add_css_class('navigation-sidebar')
        nav.add_css_class('builder-nav')
        nav.set_size_request(210, -1)
        root.append(nav)
        stack = Gtk.Stack(hexpand=True, vexpand=True, hhomogeneous=False, vhomogeneous=False)
        root.append(stack)
        self.navigation[title] = (nav, stack)
        for index, (name, description, keys) in enumerate(steps):
            row = Gtk.ListBoxRow()
            row_box = Gtk.Box(spacing=8)
            row_label = label(name)
            row_label.set_hexpand(True)
            row_label.set_valign(Gtk.Align.CENTER)
            row_box.append(row_label)
            count_badge = Gtk.Label(label='', css_classes=['builder-count'], visible=False, valign=Gtk.Align.CENTER)
            row_box.append(count_badge)
            row.set_child(row_box)
            row.page_name = str(index)
            nav.append(row)
            self.nav_counts[(title, name)] = (count_badge, keys)
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, hexpand=True)
            page.add_css_class('builder-page')
            intro = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
            title_lbl = label(name, 'section-title')
            title_lbl.set_hexpand(True)
            desc_lbl = label(description, 'dim-label')
            desc_lbl.set_yalign(0)
            desc_lbl.set_hexpand(True)
            desc_lbl.set_max_width_chars(72)
            intro.append(title_lbl)
            intro.append(desc_lbl)
            page.append(intro)
            for key in keys:
                toggle, field = form.children[key]
                box = field.get_parent()
                box.get_parent().remove(box)
                # Collection pages need only their action and cards, not a repeated heading.
                if len(keys) == 1 and toggle is None:
                    box.remove(box.get_first_child())
                page.append(box)
            if keys == ('plots',):
                page.append(label('Live chart layout preview', 'section-title'))
                self.preview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
                self.preview.add_css_class('builder-card')
                preview_top = Gtk.Box(spacing=8)
                self.preview_title = label('', 'device-title')
                self.preview_title.set_hexpand(True)
                self.preview_meta = Gtk.Label(label='', css_classes=['gate-pill', 'gate-pill-teal'], valign=Gtk.Align.CENTER)
                preview_top.append(self.preview_title)
                preview_top.append(self.preview_meta)
                self.preview.append(preview_top)
                self.preview_y = label('', 'gate-caption')
                self.preview_x = label('', 'gate-caption')
                self.preview_x.set_halign(Gtk.Align.END)
                self.preview.append(self.preview_y)
                self.preview_canvas = Gtk.Picture(height_request=148, content_fit=Gtk.ContentFit.CONTAIN)
                self.preview.append(self.preview_canvas)
                self.preview.append(self.preview_x)
                page.append(self.preview)
                page.append(label('Previews the first configured chart. Real measurement data renders after a run.', 'dim-label'))
            scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
            scroll.set_child(page)
            stack.add_named(scroll, str(index))
        def selected(_, row):
            if row:
                stack.set_visible_child_name(row.page_name)
                visible_page = stack.get_visible_child()
                if visible_page is not None:
                    visible_page.queue_resize()
                if not self._building:
                    self.update_suggestions()
                    self.refresh_expressions()
                    self.update_nav_counts()
                    if hasattr(self, 'preview'):
                        self.update_preview()
        nav.connect('row-selected', selected)
        nav.select_row(nav.get_row_at_index(0))
        return root

    def _safe_spec(self):
        try:
            return self.form_spec()
        except ValueError:
            # Read partial entries safely so fx picker and previews stay responsive mid-edit.
            spec = copy.deepcopy(getattr(self, 'original', {}))
            testing = getattr(self, 'forms', {}).get('Testing')
            if not testing:
                return spec
            for key in ('parameters', 'axes', 'measurements', 'secondary_measurements', 'derived', 'waveforms'):
                if key not in testing.children:
                    continue
                toggle, field = testing.children[key]
                if toggle is not None and not toggle.get_active():
                    spec.pop(key, None)
                    continue
                if field.kind == 'object':
                    collected = {}
                    for _, entry, child in field.rows:
                        name = entry.get_text().strip()
                        if not name:
                            continue
                        try:
                            collected[name] = child.value()
                        except ValueError:
                            collected[name] = {k: f.entry.get_text() for k, (_, f) in child.children.items() if hasattr(f, 'entry') and isinstance(f.entry, Gtk.Entry)}
                    spec[key] = collected
                elif field.kind == 'array':
                    collected = []
                    for _, _, child in field.rows:
                        try:
                            collected.append(child.value())
                        except ValueError:
                            pass
                    spec[key] = collected
            return spec

    def expression_context(self):
        spec = self._safe_spec()
        params = spec.get('parameters', {}) if isinstance(spec.get('parameters'), dict) else {}
        param_vals = {}
        for key, meta in params.items():
            if isinstance(meta, dict):
                default = meta.get('default')
                if not isinstance(default, bool) and isinstance(default, (int, float)) and math.isfinite(default):
                    param_vals[key] = float(default)
        cap_specs = role_capability_specs(self.roles)
        cap_values = role_capability_values(self.devices)
        axes = {}
        axis_first = {}
        base_eval = dict(cap_values, **param_vals)
        base_allowed = set(base_eval) | set(cap_specs)
        for axis in spec.get('axes', []):
            if not isinstance(axis, dict):
                continue
            axis_id = axis.get('id', '').strip() if isinstance(axis.get('id'), str) else ''
            if not axis_id:
                continue
            axes[axis_id] = (axis.get('label') or axis_id, axis.get('unit', ''))
            first_expr = axis['values'][0] if axis.get('values') else axis.get('start')
            if first_expr is not None:
                try:
                    val = Expression(first_expr, base_allowed).evaluate(base_eval)
                    if not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val):
                        axis_first[axis_id] = float(val)
                except ValueError:
                    pass
        measured = dict(BASE_METRICS)
        for section in ('measurements', 'secondary_measurements'):
            for key, meta in (spec.get(section) or {}).items():
                if isinstance(meta, dict):
                    measured[key] = (meta.get('label') or key, meta.get('unit', ''))
        derived = {}
        for key, meta in (spec.get('derived') or {}).items():
            if isinstance(meta, dict):
                derived[key] = (meta.get('label') or key, meta.get('unit', ''))
        derived.update(waveform_columns(spec))
        return dict(
            parameters=params,
            param_values=param_vals,
            cap_specs=cap_specs,
            cap_values=cap_values,
            axes=axes,
            axis_first=axis_first,
            measured=measured,
            derived=derived,
        )

    def evaluate_expression_number(self, text, scope='base'):
        ctx = self.expression_context()
        base_names = set(ctx['parameters']) | set(ctx['cap_specs'])
        allowed = set(base_names)
        eval_values = dict(ctx['cap_values'], **ctx['param_values'])
        if scope in ('axes', 'measured', 'full'):
            allowed |= set(ctx['axes'])
            eval_values.update(ctx['axis_first'])
        try:
            value = Expression(text, allowed).evaluate(eval_values)
        except ValueError:
            return None
        if not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value):
            return float(value)
        return None

    def evaluate_expression_preview(self, text, scope='base', unit=''):
        ctx = self.expression_context()
        base_names = set(ctx['parameters']) | set(ctx['cap_specs'])
        axis_names = set(ctx['axes'])
        measured_names = set(ctx['measured'])
        derived_names = set(ctx['derived'])
        if scope == 'base':
            allowed = base_names
        elif scope == 'axes':
            allowed = base_names | axis_names
        elif scope == 'measured':
            allowed = base_names | axis_names | measured_names
        else:
            allowed = base_names | axis_names | measured_names | derived_names
        try:
            compiled = Expression(text, allowed)
        except ValueError as exc:
            return 'error', '⚠ ' + str(exc)
        runtime_refs = sorted(compiled.names & (measured_names | derived_names))
        if runtime_refs:
            shown = ', '.join(runtime_refs[:4]) + ('…' if len(runtime_refs) > 4 else '')
            return 'dynamic', 'Live formula · uses ' + shown
        eval_values = dict(ctx['cap_values'], **ctx['param_values'])
        if scope != 'base':
            eval_values.update(ctx['axis_first'])
        value = compiled.evaluate(eval_values)
        if isinstance(value, bool):
            return 'ok', '= ' + ('true' if value else 'false')
        if isinstance(value, (int, float)) and math.isfinite(value):
            suffix = (' ' + unit) if unit else ''
            used_bound_caps = compiled.names & set(ctx['cap_values'])
            note = '  (from bound equipment)' if used_bound_caps else ''
            return 'ok', f'= {value:.6g}{suffix}{note}'
        missing_caps = sorted(name for name in compiled.names if name in ctx['cap_specs'] and name not in ctx['cap_values'])
        if missing_caps:
            return 'dynamic', 'Dynamic · resolves ' + ', '.join(missing_caps) + ' from bound equipment'
        missing_axes = sorted(name for name in compiled.names if name in axis_names and name not in eval_values)
        if missing_axes:
            return 'dynamic', 'Per sweep point · uses ' + ', '.join(missing_axes)
        return 'error', '⚠ Cannot evaluate at current starting values'

    def unique_parameter_key(self, base):
        ctx = self.expression_context()
        used = (set(ctx['parameters']) | set(ctx['axes']) | set(ctx['measured']) |
                set(ctx['derived']) | {'quality', 'secondary_quality'} | RESERVED)
        candidate = slugify_identifier(base)
        if candidate not in used:
            return candidate
        index = 2
        while f'{candidate}_{index}' in used:
            index += 1
        return f'{candidate}_{index}'

    def parameterize_field(self, field, key=None, label_text=None, unit=None,
                           default=None, minimum=None, maximum=None, step=None, value_type=None):
        defaults = field.parameterize_defaults()
        key = defaults['key'] if key is None else key.strip()
        label_text = defaults['label'] if label_text is None else label_text.strip()
        unit = defaults['unit'] if unit is None else unit.strip()
        value_type = defaults['type'] if value_type is None else value_type
        default = defaults['default'] if default is None else default
        minimum = defaults['min'] if minimum is None else minimum
        maximum = defaults['max'] if maximum is None else maximum
        step = defaults['step'] if step is None else step
        identifier(key)
        if not label_text:
            raise ValueError('Display name cannot be empty')
        ctx = self.expression_context()
        used = set(ctx['parameters']) | set(ctx['axes']) | set(ctx['measured']) | set(ctx['derived']) | {'quality', 'secondary_quality'}
        if key in used:
            raise ValueError(f'Formula name "{key}" is already in use')
        if value_type not in ('number', 'integer'):
            raise ValueError('Parameter type must be number or integer')
        for val, fname in ((default, 'Starting value'), (minimum, 'Minimum'), (maximum, 'Maximum'), (step, 'Step')):
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
                raise ValueError(fname + ' must be finite numeric data')
        if not minimum <= default <= maximum or step <= 0:
            raise ValueError('Starting value must be between Minimum and Maximum, with Step > 0')
        if value_type == 'integer' and any(int(v) != v for v in (default, minimum, maximum, step)):
            raise ValueError('Whole-number inputs require integer values for default, range, and step')
        if value_type == 'integer':
            default, minimum, maximum, step = int(default), int(minimum), int(maximum), int(step)
        params_form = self.forms['Testing'].children['parameters'][1]
        new_param = dict(label=label_text, unit=unit, default=default, min=minimum, max=maximum, step=step, type=value_type)
        params_form.add_row(new_param, key, expanded=False)
        field.entry.set_text(key)
        self.update_suggestions()
        self.refresh_expressions()
        self.update_nav_counts()
        return key

    def refresh_parameter_usage(self):
        if not hasattr(self, 'forms') or self._building or self._refreshing_usage:
            return
        self._refreshing_usage = True
        try:
            testing = self.forms.get('Testing')
            if not testing or 'parameters' not in testing.children:
                return
            params_form = testing.children['parameters'][1]
            counts = {}
            def scan(field):
                if field.is_expression:
                    for name in extract_expression_names(field.entry.get_text()):
                        counts[name] = counts.get(name, 0) + 1
                if field.kind == 'nullable_object':
                    if field.enabled.get_active():
                        scan(field.nested)
                    return
                for toggle, child in field.children.values():
                    if toggle is None or toggle.get_active():
                        scan(child)
                for _, _, child in field.rows:
                    scan(child)
            scan(testing)
            params_form.usage_counts = counts
            params_form.refresh_row_summaries()
        finally:
            self._refreshing_usage = False

    def refresh_expressions(self):
        if not hasattr(self, 'forms') or self._building:
            return
        def visit(field):
            if field.is_expression:
                field.refresh_preview()
            if field.kind == 'nullable_object':
                visit(field.nested)
                return
            for _, child in field.children.values():
                visit(child)
            for _, _, child in field.rows:
                visit(child)
        for form in self.forms.values():
            visit(form)
        self.refresh_parameter_usage()

    def update_nav_counts(self):
        if not hasattr(self, 'nav_counts'):
            return
        for (title, _), (badge, keys) in self.nav_counts.items():
            form = self.forms.get(title)
            if not form:
                continue
            total = 0
            has_collection = False
            for key in keys:
                if key not in form.children:
                    continue
                toggle, field = form.children[key]
                if field.kind in ('array', 'object') and not field.children:
                    has_collection = True
                    if toggle is None or toggle.get_active():
                        total += len(field.rows)
            badge.set_visible(has_collection and total > 0)
            if total > 0:
                badge.set_text(str(total))

    def update_suggestions(self):
        if not hasattr(self, 'forms'):
            return
        try:
            spec = self.form_spec()
        except ValueError:
            return
        metrics = {'elapsed_s': 'Elapsed time (s)', 'quality': 'Reading quality'}
        for axis in spec.get('axes', []):
            metrics[axis.get('id', '')] = axis.get('label') or axis.get('id', '')
        for key in ('measurements', 'derived', 'secondary_measurements'):
            for name, item in spec.get(key, {}).items():
                metrics[name] = item.get('label', name) + (f" ({item['unit']})" if item.get('unit') else '')
        for name, item in spec.get('reduce', {}).get('metrics', {}).items():
            metrics[name] = item.get('label', name)
        self.metric_labels = metrics
        def visit(field):
            field.display_names = metrics
            field.on_added = lambda: (self.update_suggestions(), self.refresh_expressions(), self.update_nav_counts())
            field.on_edit = lambda: (self.update_preview(), self.update_nav_counts(), self.refresh_expressions())
            if field.name in ('x', 'y', 'series', 'column'):
                field.suggest(metrics)
            elif field.name == 'role':
                field.suggest({key: item.get('name', key) for key, item in self.roles.items()} if isinstance(self.roles, dict) else self.roles)
            elif field.name == 'quantity':
                field.suggest(['voltage', 'current', 'temperature'])
            if field.kind == 'nullable_object':
                visit(field.nested)
            for _, child in field.children.values():
                visit(child)
            for _, _, child in field.rows:
                visit(child)
        for form in self.forms.values():
            visit(form)

    def update_preview(self):
        if not hasattr(self, 'preview_title'):
            return
        try:
            plots = self.forms['Output visualization'].children['plots'][1].value()
        except ValueError:
            return
        plot = plots[0] if plots else {}
        self.preview_title.set_text(plot.get('title') or 'Your chart')
        kind = plot.get('kind', 'line')
        x_scale = plot.get('x_scale', 'linear')
        y_scale = plot.get('y_scale', 'linear')
        has_series = bool(plot.get('series'))
        self.preview_meta.set_text(f"{CHOICES.get(kind, kind)} · {x_scale}/{y_scale}")
        self.preview_y.set_text('↑  ' + (plot.get('y_label') or getattr(self, 'metric_labels', {}).get(plot.get('y'), plot.get('y')) or 'Choose a vertical result'))
        self.preview_x.set_text('→  ' + (plot.get('x_label') or getattr(self, 'metric_labels', {}).get(plot.get('x'), plot.get('x')) or 'Choose a horizontal axis'))
        if hasattr(self, 'preview_canvas'):
            try:
                self.preview_canvas.set_paintable(chart_preview_texture(kind, x_scale, y_scale, has_series))
            except GLib.Error:
                self.preview_canvas.set_paintable(None)

    def check_test(self, *_):
        try:
            spec, _ = validate_test(self.get_spec(), self.roles)
            cap_names = role_capability_names(self.roles)
            cap_values = role_capability_values(self.devices)
            values = dict(cap_values, **parameter_values(spec, {}))
            allowed = set(values) | cap_names
            unresolved_caps = set()
            for axis in spec['axes']:
                exprs = axis['values'] if 'values' in axis else [axis['start'], axis['stop'], axis['step']]
                for expr in exprs:
                    unresolved_caps |= (Expression(expr, allowed).names & cap_names) - set(cap_values)
            if not spec['axes']:
                unresolved_caps |= (Expression(spec['acquisition']['repeat'], allowed).names & cap_names) - set(cap_values)
            try:
                if spec['axes']:
                    count = len(expand_axes(spec, values, allowed=allowed))
                else:
                    count = evaluate_number(spec['acquisition']['repeat'], values, 'Capture points', allowed=allowed)
                self.error.remove_css_class('error')
                self.error.add_css_class('gate-good')
                source = ' (using bound equipment limits)' if cap_values else ''
                self.error.set_text(f"✓  Definition valid · {int(count)} points at starting values{source}. Equipment is checked before a run.")
            except ValueError as exc:
                if unresolved_caps and 'unavailable instrument capability' in str(exc):
                    self.error.remove_css_class('error')
                    self.error.add_css_class('gate-good')
                    caps_list = ', '.join(sorted(unresolved_caps))
                    self.error.set_text(f"✓  Definition valid · uses instrument capabilities ({caps_list}) — point count resolves when equipment is bound.")
                else:
                    raise
        except (ValueError, TypeError) as exc:
            self.error.remove_css_class('gate-good')
            self.error.add_css_class('error')
            self.error.set_text('Needs attention: ' + str(exc))

    def form_spec(self):
        spec = copy.deepcopy(self.original)
        for form in self.forms.values():
            for key in form.schema['properties']:
                spec.pop(key, None)
            spec.update(form.value())
        return spec

    def json_spec(self):
        buffer = self.raw.get_buffer()
        spec = json.loads(buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False))
        if not isinstance(spec, dict):
            raise ValueError('A test specification must be a JSON object')
        return spec

    def get_spec(self):
        if self.raw_dirty:
            raise ValueError('Load the edited JSON into the builder before saving.')
        return self.form_spec()

    def load_json(self, *_):
        try:
            self.set_spec(self.json_spec())
        except (ValueError, TypeError, KeyError) as exc:
            self.error.set_text('Unable to load JSON: ' + str(exc))

    def refresh_json(self, *_):
        try:
            if self.raw_dirty:
                raise ValueError('Load the edited JSON before refreshing to preserve your changes.')
            self.raw.get_buffer().set_text(json.dumps(self.form_spec(), indent=2))
            self.raw_dirty = False
            self.error.set_text('')
        except ValueError as exc:
            self.error.set_text(str(exc))
