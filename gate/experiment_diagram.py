"""Vector artwork, chart previews and interactive terminal schematic for experiments."""
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
from gate.desktop import column, pill, short_label

COLORS = ('#2dd4bf', '#60a5fa', '#fbbf24', '#c084fc', '#38bdf8', '#fb7185')


def svg_texture(width, height, body):
    # Only fixed artwork and numeric layout go into SVG; user text uses native GTK widgets.
    loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
    loader.write((f'<svg xmlns="http://www.w3.org/2000/svg" width="{width * 2}" height="{height * 2}" '
                  f'viewBox="0 0 {width} {height}">{body}</svg>').encode())
    loader.close()
    return Gdk.Texture.new_for_pixbuf(loader.get_pixbuf())


def starter_image(kind):
    """Dark-blueprint schematic thumbnails that harmonize with both dark and light themes."""
    bg, border, ink, accent, secondary = {
        'blank': ('#131d26', '#2a3f52', '#94a3b8', '#2dd4bf', '#38bdf8'),
        'capture': ('#102124', '#1f4b4d', '#cbd5e1', '#2dd4bf', '#38bdf8'),
        'converter': ('#18192b', '#393261', '#cbd5e1', '#c084fc', '#fbbf24'),
    }[kind]
    body = f'''<rect x="0.5" y="0.5" width="227" height="99" rx="9" fill="{bg}" stroke="{border}" stroke-width="1"/>
      <defs><pattern id="dots" width="12" height="12" patternUnits="userSpaceOnUse">
      <circle cx="6" cy="6" r="0.9" fill="{ink}" opacity=".18"/></pattern></defs>
      <rect width="228" height="100" rx="9" fill="url(#dots)"/>
      <g fill="#1c2a36" stroke="{ink}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">'''
    if kind == 'blank':
        body += f'''<rect x="78" y="19" width="72" height="62" rx="9" fill="rgba(45,212,191,0.06)" stroke="{accent}" stroke-dasharray="5 4"/>
          <path stroke="{accent}" stroke-width="3.2" d="M104 50h20m-10-10v20"/>
          <path stroke="{ink}" opacity=".55" d="M54 35h16m-16 15h16m-16 15h16m88-30h16m-16 15h16m-16 15h16"/>'''
    elif kind == 'capture':
        body += f'''<path fill="none" stroke="{accent}" stroke-width="2.6"
          d="M84 35h20q10 0 10 10v1q0 10 10 10h16"/>
          <path fill="none" stroke="{secondary}" stroke-width="2.6"
          d="M84 65h16q8 0 8 7t8 7h46q9 0 9-9V56"/>
          <rect x="34" y="16" width="50" height="68" rx="7" stroke="{secondary}"/>
          <rect x="42" y="24" width="34" height="18" rx="3" fill="{bg}" stroke="{accent}" stroke-width="1.4"/>
          <path stroke="{accent}" fill="none" stroke-width="1.8" d="M46 34h5l4-6 5 10 4-6h8"/>
          <circle cx="59" cy="57" r="9" fill="{bg}" stroke="{ink}"/>
          <path d="M59 57l5-5M47 75h5m14 0h5"/>
          <rect x="140" y="25" width="54" height="39" rx="6" stroke="{accent}"/>
          <rect x="148" y="33" width="15" height="12" rx="2" fill="{bg}" stroke="{ink}" stroke-width="1.4"/>
          <path d="M170 35h15m-15 7h12"/>
          <circle cx="149" cy="56" r="3" fill="{accent}" stroke="none"/>
          <circle cx="171" cy="56" r="3" fill="{secondary}" stroke="none"/>'''
    else:
        body += f'''<path fill="none" stroke="{secondary}" stroke-width="2.6" d="M64 41h31m-31 18h31"/>
          <path fill="none" stroke="{accent}" stroke-width="2.6" d="M133 41h31m-31 18h31"/>
          <rect x="12" y="26" width="52" height="48" rx="6" stroke="{secondary}"/>
          <rect x="19" y="34" width="24" height="15" rx="3" fill="{bg}" stroke="{secondary}" stroke-width="1.3"/>
          <path stroke="{secondary}" d="M50 41h7m-3.5-3.5v7"/>
          <path d="M50 58h7M20 61h4m7 0h4"/>
          <rect x="95" y="24" width="38" height="52" rx="7" fill="rgba(192,132,252,0.18)" stroke="{accent}"/>
          <path stroke="#f8fafc" fill="none" stroke-width="2" d="M103 44h10v11h12M106 64h16"/>
          <rect x="164" y="26" width="52" height="48" rx="6" stroke="{accent}"/>
          <path fill="none" stroke="{accent}" stroke-width="1.9" d="M171 50h6l4-9 6 18 6-18 6 18 5-9h6"/>'''
    try:
        return Gtk.Picture(paintable=svg_texture(228, 100, body + '</g>'), height_request=96,
                           content_fit=Gtk.ContentFit.CONTAIN)
    except GLib.Error:
        return Gtk.Image(icon_name='applications-science-symbolic', pixel_size=48, height_request=96)


def test_symbol(kind):
    """Adaptive pictograms for sampled trace, efficiency curve, stepped load and custom sweeps."""
    paths = {
        'capture': 'M5 21h5l4-9 5 17 6-20 4 12h6',
        'efficiency': 'M7 31Q14 6 33 13M7 8v23h27',
        'maximum_output_current': 'M6 31h7v-7h7v-7h7v-7h7',
        'sweep': 'M7 29L15 21L23 24L33 11M7 8v23h27',
    }
    palette = {
        'capture': ('rgba(45,212,191,0.16)', 'rgba(45,212,191,0.45)', '#2dd4bf'),
        'efficiency': ('rgba(192,132,252,0.16)', 'rgba(192,132,252,0.45)', '#c4b5fd'),
        'maximum_output_current': ('rgba(251,191,36,0.16)', 'rgba(251,191,36,0.45)', '#fcd34d'),
        'sweep': ('rgba(56,189,248,0.16)', 'rgba(56,189,248,0.45)', '#7dd3fc'),
    }
    key = kind if kind in paths else 'sweep'
    fill, border, ink = palette[key]
    try:
        art = svg_texture(40, 40, f'''<rect x="1" y="1" width="38" height="38" rx="9" fill="{fill}" stroke="{border}" stroke-width="1.2"/>
            <path d="{paths[key]}" fill="none" stroke="{ink}" stroke-width="2.3"
                  stroke-linecap="round" stroke-linejoin="round"/>''')
        return Gtk.Image(paintable=art, pixel_size=38)
    except GLib.Error:
        return Gtk.Image(icon_name='applications-science-symbolic', pixel_size=38)


def chart_preview_texture(kind='line', x_scale='linear', y_scale='linear', has_series=False):
    """Render a crisp live vector preview of the configured chart style and scales."""
    w, h = 420, 148
    x0, y0, x1, y1 = 42, 16, 400, 126
    grid = []
    xs = [0.0, 0.25, 0.5, 0.75, 1.0] if x_scale != 'log' else [0.0, 0.30, 0.54, 0.74, 0.89, 1.0]
    ys = [0.0, 0.33, 0.66, 1.0] if y_scale != 'log' else [0.0, 0.32, 0.60, 0.82, 1.0]
    for frac in xs:
        px = x0 + frac * (x1 - x0)
        grid.append(f'<line x1="{px:.1f}" y1="{y0}" x2="{px:.1f}" y2="{y1}" stroke="#94a3b8" stroke-opacity="0.14" stroke-dasharray="3 4"/>')
    for frac in ys:
        py = y1 - frac * (y1 - y0)
        grid.append(f'<line x1="{x0}" y1="{py:.1f}" x2="{x1}" y2="{py:.1f}" stroke="#94a3b8" stroke-opacity="0.14" stroke-dasharray="3 4"/>')
    pts1 = [(0.05, 0.28), (0.18, 0.62), (0.34, 0.80), (0.52, 0.86), (0.72, 0.82), (0.92, 0.72)]
    pts2 = [(0.05, 0.18), (0.18, 0.46), (0.34, 0.63), (0.52, 0.69), (0.72, 0.65), (0.92, 0.54)]

    def to_xy(pts):
        return [(x0 + fx * (x1 - x0), y1 - fy * (y1 - y0)) for fx, fy in pts]

    curves = []
    series_list = [(pts1, '#2dd4bf')] + ([(pts2, '#60a5fa')] if has_series else [])
    for pts, color in series_list:
        coords = to_xy(pts)
        if kind != 'scatter':
            d = 'M' + ' L'.join(f'{x:.1f} {y:.1f}' for x, y in coords)
            curves.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>')
        for x, y in coords:
            r = 4.2 if kind == 'scatter' else 3.2
            curves.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{color}" stroke="#0f1922" stroke-width="1.3"/>')

    body = f'''<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10" fill="#101b24" stroke="#263847" stroke-width="1"/>
      {''.join(grid)}
      <path d="M{x0} {y0} V{y1} H{x1}" fill="none" stroke="#94a3b8" stroke-opacity="0.55" stroke-width="1.4"/>
      {''.join(curves)}'''
    return svg_texture(w, h, body)


class WiringBoard(Gtk.Box):
    """Interactive bench-to-DUT wiring schematic with color-matched ports and Bezier routing."""
    def __init__(self, endpoints, pairs, on_pin=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.ports = {}
        self.port_dots = {}
        self.positions = {}
        self.on_pin = on_pin
        self.anchor = None
        self.pairs = []
        self.pin_labels = dict(endpoints)

        # Top status bar: clear hint + connection status pill.
        top = Gtk.Box(spacing=10)
        self.hint = Gtk.Label(xalign=0, wrap=True, hexpand=True, css_classes=['device-title'])
        self.status_pill = pill('0 wired', 'muted')
        top.append(self.hint)
        top.append(self.status_pill)
        self.append(top)

        frame = column(spacing=8, css_classes=['wire-board-frame'])
        self.append(frame)

        # Column headers clearly separating Bench Equipment from Device Under Test.
        headers = Gtk.Box(spacing=12)
        left_hdr = Gtk.Label(label='BENCH EQUIPMENT', xalign=0, hexpand=True, css_classes=['wire-group-header'])
        mid_hdr = Gtk.Label(label='WIRES', css_classes=['wire-group-header'])
        right_hdr = Gtk.Label(label='DEVICE UNDER TEST', xalign=1, hexpand=True, css_classes=['wire-group-header', 'wire-group-dut'])
        headers.append(left_hdr)
        headers.append(mid_hdr)
        headers.append(right_hdr)
        frame.append(headers)

        grid = Gtk.Grid(row_homogeneous=True, column_spacing=0)
        frame.append(grid)

        counts = [0, 0]
        for key, label in endpoints:
            side = int(key.startswith('dut.'))
            row = counts[side]
            counts[side] += 1
            self.positions[key] = (side, row)
            title, _, terminal = label.rpartition(' · ')
            text = column(spacing=1, hexpand=True)
            text.append(short_label(title, css_classes=['gate-caption']))
            text.append(short_label(terminal, css_classes=['device-title']))
            dot = Gtk.Label(label='●', css_classes=['port-dot'], valign=Gtk.Align.CENTER)
            content = Gtk.Box(spacing=8)
            content.append(dot if side else text)
            content.append(text if side else dot)
            css = ['pin', 'dut-pin'] if side else ['pin']
            pin = Gtk.Button(child=content, tooltip_text=label, css_classes=css,
                             valign=Gtk.Align.CENTER, hexpand=True, width_request=185)
            pin.update_property([Gtk.AccessibleProperty.LABEL], [label])
            if on_pin:
                pin.connect('clicked', lambda _, key=key: self.choose(key))
            else:
                pin.set_can_target(False)
                pin.set_focusable(False)
            grid.attach(pin, side * 2, row, 1, 1)
            self.ports[key] = pin
            self.port_dots[key] = dot

        self.rows = max(counts + [1])
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.FILL, hexpand=True, width_request=150)
        grid.attach(self.picture, 1, 0, 1, self.rows)
        self.update_pairs(pairs)

    def choose(self, key):
        first = self.anchor
        if first:
            self.ports[first].remove_css_class('pending')
            self.anchor = None
            if key != first:
                self.on_pin(first, key)
        else:
            self.anchor = key
            self.ports[key].add_css_class('pending')
        self.update_hint()

    def update_hint(self):
        if self.anchor:
            text = f'{self.pin_labels[self.anchor]} selected — click another terminal to wire, or click again to cancel.'
            self.status_pill.set_text('Selecting…')
            self._set_pill_tone('warn')
        else:
            used = {key for pair in self.pairs for key in pair}
            remaining = len(self.ports) - len(used)
            count = len(self.pairs)
            text = f'{count} connection' + ('' if count == 1 else 's') + '  ·  '
            if remaining == 0 and self.ports:
                text += 'All terminals connected'
                self.status_pill.set_text('Complete')
                self._set_pill_tone('good')
            elif remaining:
                text += f'{remaining} terminal' + ('' if remaining == 1 else 's') + ' left'
                self.status_pill.set_text(f'{len(used)}/{len(self.ports)} wired')
                self._set_pill_tone('warn' if count else 'muted')
            else:
                text += 'No terminals defined'
                self.status_pill.set_text('Empty')
                self._set_pill_tone('muted')
        self.hint.set_text(text)

    def _set_pill_tone(self, tone):
        for name in ('good', 'warn', 'muted', 'teal', 'danger'):
            self.status_pill.remove_css_class('gate-pill-' + name)
        self.status_pill.add_css_class('gate-pill-' + tone)

    def update_pairs(self, pairs):
        valid = [(i, a, b) for i, (a, b) in enumerate(pairs) if a in self.ports and b in self.ports and a != b]
        self.pairs = [(a, b) for _, a, b in valid]
        self.update_hint()

        # Track the primary wire color attached to each terminal port.
        pin_colors = {}
        for i, a, b in valid:
            color = COLORS[i % len(COLORS)]
            pin_colors.setdefault(a, color)
            pin_colors.setdefault(b, color)

        for key, pin in self.ports.items():
            dot = self.port_dots[key]
            if key in pin_colors:
                pin.add_css_class('wired')
                dot.set_markup(f'<span foreground="{pin_colors[key]}">●</span>')
            else:
                pin.remove_css_class('wired')
                dot.set_text('○')

        # Draw smooth, haloed Bezier connections aligned to row centers.
        row_h = 62
        width = 240
        height = self.rows * row_h
        paths = []
        for i, a, b in valid:
            side, row = self.positions[a]
            other, end = self.positions[b]
            x, y = (width - 6 if side else 6), row * row_h + row_h / 2
            u, v = (width - 6 if other else 6), end * row_h + row_h / 2
            bend = 112 if side != other else 48 + (i % 5) * 20
            cx1 = width - bend if side else bend
            cx2 = width - bend if other else bend
            d = f'M{x} {y} C{cx1} {y} {cx2} {v} {u} {v}'
            color = COLORS[i % len(COLORS)]
            paths.append(f'<path d="{d}" stroke="#0b141a" stroke-opacity="0.7" stroke-width="6" fill="none" stroke-linecap="round"/>')
            paths.append(f'<path d="{d}" stroke="{color}" stroke-width="3" fill="none" stroke-linecap="round"/>')
            paths.append(f'<circle cx="{x}" cy="{y}" r="3.5" fill="{color}"/>')
            paths.append(f'<circle cx="{u}" cy="{v}" r="3.5" fill="{color}"/>')
        try:
            self.picture.set_paintable(svg_texture(width, height, ''.join(paths)) if paths else None)
        except GLib.Error:
            self.picture.set_paintable(None)
