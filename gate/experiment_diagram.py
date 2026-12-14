"""Vector artwork and keyboard-accessible terminal diagram for experiment drafts."""
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
from gate.desktop import column, short_label

COLORS = ('#098b79', '#5278cd', '#ce7829', '#9561bd', '#357eaa', '#c55272')


def svg_texture(width, height, body):
    # Only the fixed artwork and numeric layout below go into the SVG.
    # User-entered labels are native GTK widgets, never XML.
    loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
    loader.write((f'<svg xmlns="http://www.w3.org/2000/svg" width="{width * 2}" height="{height * 2}" '
                  f'viewBox="0 0 {width} {height}">{body}</svg>').encode())
    loader.close()
    return Gdk.Texture.new_for_pixbuf(loader.get_pixbuf())


def starter_image(kind):
    """Three miniature bench diagrams with a shared grid and component shapes."""
    bg, ink, accent = {
        'blank': ('#e6edf4', '#344f6e', '#7493ba'),
        'capture': ('#dbf4ec', '#165d58', '#0a9981'),
        'converter': ('#edeafb', '#514084', '#8867cc'),
    }[kind]
    body = f'''<rect width="228" height="100" rx="9" fill="{bg}"/>
      <defs><pattern id="dots" width="10" height="10" patternUnits="userSpaceOnUse">
      <circle cx="4" cy="5" r="1" fill="{ink}" opacity=".16"/></pattern></defs>
      <rect width="228" height="100" fill="url(#dots)"/>
      <g fill="white" stroke="{ink}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round">'''
    if kind == 'blank':
        body += f'''<rect x="79" y="20" width="70" height="60" rx="9" stroke-dasharray="5 5"/>
          <path stroke="{accent}" stroke-width="4" d="M102 50h24m-12-12v24"/>
          <path d="M59 36h11m-11 14h11m-11 14h11m88-28h11m-11 14h11m-11 14h11"/>'''
    elif kind == 'capture':
        body += f'''<path fill="none" stroke="{accent}" stroke-width="3"
          d="M83 34h20q10 0 10 10v1q0 10 10 10h20M83 66h15q7 0 7 7t7 7h46q9 0 9-9V55"/>
          <rect x="39" y="16" width="46" height="68" rx="7"/>
          <rect x="46" y="23" width="32" height="18" rx="2" fill="{bg}"/>
          <path stroke="{accent}" fill="none" d="M50 33h6l4-6 5 10 4-6h5"/>
          <circle cx="62" cy="56" r="9"/><path d="M62 56l5-5M51 75h4m14 0h4"/>
          <rect x="136" y="24" width="54" height="39" rx="5"/>
          <path d="M145 34h15v11h-15zM169 34h12m-12 7h12"/>
          <circle cx="146" cy="55" r="3" fill="{accent}"/><circle cx="167" cy="55" r="3"/>'''
    else:
        body += f'''<path fill="none" stroke="{accent}" stroke-width="3"
          d="M62 41h35m-35 18h35m34-18h35m-35 18h35"/>
          <rect x="12" y="28" width="52" height="44" rx="5"/>
          <rect x="19" y="35" width="24" height="15" rx="2" fill="{bg}"/>
          <path d="M50 42h7m-3.5-3.5v7M50 58h7M20 60h4m7 0h4"/>
          <rect x="95" y="27" width="38" height="46" rx="5" fill="{ink}"/>
          <path stroke="white" fill="none" d="M102 45h10v10h13M107 63h14"/>
          <rect x="164" y="28" width="52" height="44" rx="5"/>
          <path fill="none" d="M170 50h6l4-8 6 16 6-16 6 16 5-8h7"/>'''
    try:
        return Gtk.Picture(paintable=svg_texture(228, 100, body + '</g>'), height_request=100,
                           content_fit=Gtk.ContentFit.CONTAIN)
    except GLib.Error:
        return Gtk.Image(icon_name='applications-science-symbolic', pixel_size=48, height_request=100)


class WiringBoard(Gtk.Box):
    """Each pin occupies one grid row. Its stable ID is independent of its label."""
    def __init__(self, endpoints, pairs, on_pin=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.ports = {}
        self.positions = {}
        self.on_pin = on_pin
        self.anchor = None
        self.pairs = []
        self.pin_labels = dict(endpoints)
        self.hint = Gtk.Label(xalign=0, wrap=True, css_classes=['device-title'])
        self.append(self.hint)
        grid = Gtk.Grid(row_homogeneous=True, css_classes=['wire-board'])
        self.append(grid)
        counts = [0, 0]
        for key, label in endpoints:
            side = int(key.startswith('dut.'))
            row = counts[side]
            counts[side] += 1
            self.positions[key] = (side, row)
            title, _, terminal = label.rpartition(' · ')
            text = column(spacing=2, hexpand=True)
            text.append(short_label(title, css_classes=['gate-caption']))
            text.append(short_label(terminal, css_classes=['device-title']))
            dot = Gtk.Label(label='●', css_classes=['port-dot'])
            content = Gtk.Box(spacing=8)
            content.append(dot if side else text)
            content.append(text if side else dot)
            pin = Gtk.Button(child=content, tooltip_text=label, css_classes=['pin'],
                             valign=Gtk.Align.CENTER, hexpand=True, width_request=180)
            pin.update_property([Gtk.AccessibleProperty.LABEL], [label])
            if on_pin:
                pin.connect('clicked', lambda _, key=key: self.choose(key))
            else:
                pin.set_can_target(False)
                pin.set_focusable(False)
            grid.attach(pin, side * 2, row, 1, 1)
            self.ports[key] = pin
        self.rows = max(counts + [1])
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.FILL, hexpand=True, width_request=120)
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
            text = f'{self.pin_labels[self.anchor]} selected. Choose another terminal or click again to cancel.'
        else:
            used = {key for pair in self.pairs for key in pair}
            remaining = len(self.ports) - len(used)
            count = len(self.pairs)
            text = f'{count} connection' + ('' if count == 1 else 's') + '  ·  '
            text += (f'{remaining} terminal' + ('' if remaining == 1 else 's') + ' left'
                     if remaining else 'All terminals connected')
        self.hint.set_text(text)

    def update_pairs(self, pairs):
        valid = [(i, a, b) for i, (a, b) in enumerate(pairs) if a in self.ports and b in self.ports and a != b]
        self.pairs = [(a, b) for _, a, b in valid]
        self.update_hint()
        used = {key for pair in self.pairs for key in pair}
        for key, pin in self.ports.items():
            if key in used:
                pin.add_css_class('wired')
            else:
                pin.remove_css_class('wired')
        # Draw links between row centres, including same-side and shared terminals.
        height = self.rows * 64
        paths = []
        for i, a, b in valid:
            side, row = self.positions[a]
            other, end = self.positions[b]
            x, y = side * 240, row * 64 + 32
            u, v = other * 240, end * 64 + 32
            bend = 115 if side != other else 45 + (i % 5) * 22
            p = f'M{x} {y} C{bend if not side else 240-bend} {y} {bend if not other else 240-bend} {v} {u} {v}'
            paths.append(f'<path d="{p}" stroke="{COLORS[i % len(COLORS)]}" stroke-width="3" fill="none"/>')
        try:
            self.picture.set_paintable(svg_texture(240, height, ''.join(paths)) if paths else None)
        except GLib.Error:
            self.picture.set_paintable(None)  # Text connections remain available.


def test_symbol(kind):
    """Pictograms for a sampled trace, an efficiency curve and a stepped load."""
    path = {
        'capture': 'M5 21h5l4-9 5 17 6-20 4 12h6',
        'efficiency': 'M6 31Q13 4 34 12M6 7v26h29',
        'maximum_output_current': 'M5 31h7v-7h8v-7h8v-7h7',
    }[kind]
    bg, ink = {'capture': ('#dbf4ec', '#096956'), 'efficiency': ('#edeafb', '#6146a6'),
               'maximum_output_current': ('#ffebd2', '#a85411')}[kind]
    try:
        art = svg_texture(40, 40, f'''<rect width="40" height="40" rx="9" fill="{bg}"/>
            <path d="{path}" fill="none" stroke="{ink}" stroke-width="2.4"
                  stroke-linecap="round" stroke-linejoin="round"/>''')
        return Gtk.Image(paintable=art, pixel_size=40)
    except GLib.Error:
        return Gtk.Image(icon_name='list-add-symbolic', pixel_size=40)
