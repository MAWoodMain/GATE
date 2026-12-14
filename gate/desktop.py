"""Shared desktop styles and small, scalable bench illustrations."""
from functools import lru_cache
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib, Pango

CSS = b'''
.gate-window { background: mix(@theme_bg_color, @theme_base_color, .38); }
.gate-window headerbar { box-shadow: none; }
.gate-window button, .gate-dialog button { border-radius: 8px; }
.gate-window > box button:not(.flat) { padding: 7px 12px; }
.gate-window button.suggested-action, .gate-dialog button.suggested-action {
  background: #08796c; color: white; border-color: transparent; text-shadow: none; box-shadow: none;
}
.gate-window button.suggested-action:hover, .gate-dialog button.suggested-action:hover { background: #09675e; }
.gate-window button.suggested-action:disabled, .gate-dialog button.suggested-action:disabled { opacity: .45; }
.gate-rail { background: #192932; color: #e0eaed; }
.gate-rail list, .gate-rail viewport { background: transparent; color: #dae4e8; }
.gate-rail list { padding: 0 12px; }
.gate-rail row { padding: 12px 14px; border-radius: 9px; }
.gate-rail row:hover, .gate-rail button:hover { background: #273d48; }
.gate-rail row:selected, .gate-rail button:checked { background: #234c4c; color: #99f3db; }
.gate-rail .sidebar-heading { color: #98adb7; font-size: .86em; font-weight: bold; margin: 24px 12px 9px; }
.gate-rail button { color: #e4eef0; background: transparent; border: 1px solid #40535d;
  box-shadow: none; text-shadow: none; font-weight: 600; }
.gate-rail button:disabled { color: #98adb7; }
.gate-brand { font-weight: 800; font-size: 21px; letter-spacing: 2px; }
.gate-rail .rail-detail { color: #acbec5; font-size: .9em; }
.gate-rail .online { color: #81e8ca; }
.gate-rail separator { background: #344650; }
.settings-title { font-size: 1.85em; font-weight: 800; letter-spacing: -.5px; }
.section-title { font-size: 1.17em; font-weight: 700; }
.settings-list, .gate-surface {
  background: @theme_base_color; color: @theme_text_color;
  border-radius: 13px; border: 1px solid alpha(@theme_fg_color, .12);
  box-shadow: 0 2px 3px alpha(black, .035);
}
.settings-list > row { padding: 12px 16px; }
.settings-list > row:first-child { border-top-left-radius: 12px; border-top-right-radius: 12px; }
.settings-list > row:last-child { border-bottom-left-radius: 12px; border-bottom-right-radius: 12px; }
.device-title { font-weight: 650; }
.gate-metric { padding: 16px 20px; }
.gate-number { font-weight: 700; font-size: 1.42em; font-feature-settings: "tnum"; }
.gate-caption { font-size: .91em; opacity: .74; }
.gate-transport { font-weight: bold; font-size: .78em; border-radius: 5px; padding: 3px 6px; background: alpha(@theme_fg_color, .07); }
.gate-inventory list { background: transparent; color: inherit; }
.gate-inventory row { padding: 14px 16px; border-bottom: 1px solid alpha(@theme_fg_color,.09); }
.gate-inventory row.last { border-bottom: none; }
.gate-inventory .device-title { font-size: 1.06em; }
.gate-inventory button.flat { padding: 5px; opacity: .8; }
.gate-inventory button.flat:hover { opacity: 1; }
.gate-good { color: mix(@theme_fg_color, #00a581, .72); }
.gate-warning { color: mix(@theme_fg_color, #f58930, .71); }
.gate-notice { padding: 10px 18px; background: alpha(#13ad94,.13); }
.gate-window notebook, .gate-dialog notebook { background: transparent; border: none; }
.gate-window notebook > header, .gate-dialog notebook > header {
  background: transparent; border-bottom: 1px solid alpha(@theme_fg_color,.14); box-shadow: none;
}
.gate-window notebook > header tab, .gate-dialog notebook > header tab {
  padding: 10px 12px; font-weight: 600; margin: 0; min-height: 20px;
}
.gate-window notebook > header tab:checked, .gate-dialog notebook > header tab:checked {
  box-shadow: inset 0 -3px #14a58e; color: mix(@theme_fg_color, #08a68a, .68);
}
.gate-window progressbar trough { min-height: 6px; border: none; background: alpha(@theme_fg_color,.1); }
.gate-window progressbar progress { margin: 0; min-height: 6px; border: none; background: #15a48b; }
.gate-window progressbar.gate-warning progress { background: #ed923e; }
.gate-window .run-panel { padding: 16px; }
.gate-window notebook > stack, .gate-dialog notebook > stack { background: transparent; }
.gate-window .flow-actions { border-top: 1px solid alpha(@theme_fg_color,.12); padding: 12px 0; }
.gate-window .gate-surface.run-panel { margin: 2px; }
.gate-dialog .form-card { padding: 14px; }
.gate-window .settings-list > row:hover { background: alpha(@theme_fg_color, .03); }
.gate-window .diagram { background: white; border: 1px solid alpha(@theme_fg_color,.12); border-radius: 10px; }
.gate-window .assignment { padding: 12px 14px; }
.gate-window .gate-rail label.sidebar-heading { margin-left: 14px; }
.gate-window .gate-rail > label.sidebar-heading { margin-left: 26px; }
.gate-window .gate-rail row label { font-weight: 500; }
.creator { background: mix(@theme_bg_color, @theme_base_color, .42); }
.creator button.starter, .creator button.pin {
  padding: 12px; background: @theme_base_color; color: @theme_text_color;
  box-shadow: none; border: 1px solid alpha(@theme_fg_color,.16); border-radius: 12px;
}
.creator button.starter:hover, .creator button.pin:hover { border-color: #11a38c; }
.creator button.starter.chosen, .creator button.pin.pending {
  background: mix(@theme_base_color,#10a992,.09); border-color: #109d88;
  box-shadow: inset 0 0 0 1px #109d88;
}
.creator .wire-board { background: alpha(#658095,.07); border-radius: 14px; padding: 14px; }
.creator button.pin { padding: 7px 12px; margin: 4px 0; }
.creator .port-dot { color: #8996a3; font-size: 1.25em; }
.creator .wired .port-dot { color: #0ca088; }
.creator .pending .port-dot { color: #da8734; }
.creator .wire-row { padding: 3px 8px; }
.creator .flow-actions { padding-top: 10px; border-top: 1px solid alpha(@theme_fg_color,.12); }
.creator .flow-actions button { padding: 7px 16px; }
.gate-window .gate-rail row:selected label { font-weight: 650; }
'''

# The diagrams deliberately show no numeric readings or output states.
ART = {
    'brand': ('#75edd2', '#18323a', 'M4 20h8l4-11 6 23 5-17 3 5h6'),
    'oscilloscope': ('#d5f3ed', '#076e63', 'M5 9h30v22H5z M9 13h17v14H9z M10 21h3l3-5 4 8 3-4h2 M30 15h1m-1 5h1m-1 5h1'),
    'multimeter': ('#e0ebff', '#295db0', 'M10 5h20v30H10z M14 9h12v7H14z M24 24a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M20 24l3-3 M15 31h1m8 0h1'),
    'power_supply': ('#ffebd2', '#a85411', 'M4 9h32v22H4z M8 13h14v9H8z M9 26h2m4 0h2 M28 14v6m-3-3h6 M26 26h4'),
    'other': ('#eae4fb', '#6445a5', 'M6 10h28v20H6z M10 20h4l3-5 5 10 3-5h5'),
}


@lru_cache(maxsize=8)
def illustration(kind):
    bg, ink, path = ART.get(kind, ART['other'])
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 40 40">
    <rect width="40" height="40" rx="10" fill="{bg}"/>
    <path fill="none" stroke="{ink}" stroke-width="{2.5 if kind == 'brand' else 1.6}"
          stroke-linecap="round" stroke-linejoin="round" d="{path}"/></svg>'''
    try:
        loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
        loader.write(svg.encode())
        loader.close()
        return Gdk.Texture.new_for_pixbuf(loader.get_pixbuf())
    except GLib.Error:
        # Minimal GTK installations may omit the SVG loader.
        return Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).lookup_icon(
            'computer-symbolic', None, 44, 1, Gtk.TextDirection.NONE, Gtk.IconLookupFlags(0))


def short_label(text='', **kwargs):
    return Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END, **kwargs)


def icon_text(icon, text):
    box = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
    box.append(Gtk.Image.new_from_icon_name(icon))
    box.append(Gtk.Label(label=text))
    return box


def column(**kwargs):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, **kwargs)


def inset(widget, vertical=24, horizontal=30):
    widget.set_margin_start(horizontal)
    widget.set_margin_end(horizontal)
    widget.set_margin_top(vertical)
    widget.set_margin_bottom(vertical)
    return widget


def display_name(name):
    # Show the manufacturer and model instead of an entire IDN frame.
    fields = name.split(',')
    if len(fields) >= 4 and fields[0] and fields[1]:
        return ' '.join(field.strip() for field in fields[:2])
    return name


def step_buttons(tabs, labels):
    bar = Gtk.Box(spacing=10, css_classes=['flow-actions'])
    back = Gtk.Button(label='Back')
    back.connect('clicked', lambda *_: tabs.prev_page())
    bar.append(back)
    status = short_label(hexpand=True, css_classes=['gate-caption'])
    bar.append(status)
    forward = Gtk.Button(css_classes=['suggested-action'])
    forward.connect('clicked', lambda *_: tabs.next_page())
    bar.append(forward)
    def update(_, page, index):
        back.set_visible(index > 0)
        status.set_text(f'Step {index + 1} of {len(labels)}')
        forward.set_visible(index + 1 < len(labels))
        if index + 1 < len(labels):
            forward.set_label(labels[index + 1] + '  →')
    tabs.connect('switch-page', update)
    update(tabs, None, 0)
    return bar
