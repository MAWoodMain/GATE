"""Ubuntu-style device and service settings; monitoring lives in GNOME Shell."""
import json
import os
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gtk
from gate.connections import communication_type, validate_resource
from gate.service import BUS, PATH
from gate.resources import documentation
from gate.experiments import BUCK_CONVERTER
from gate.desktop import CSS, category_pill, column, display_name, icon_text, illustration, inset, short_label


class Window(Gtk.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title='GATE · Devices & Settings',
                         default_width=1150, default_height=820)
        self.pending = self.closed = self.syncing = self.interval_dirty = False
        self.online = False
        self.experiments_supported = False
        self.ids = None
        self.row_kinds = {}
        self.labels, self.titles, self.device_actions = {}, {}, {}
        self.requests = set()
        self.request_callbacks = {}
        self.view_state = {}
        self.connect_buttons = {}
        self.connected = set()
        self.service_busy = self.service_check_pending = False
        self.service_state = 'Checking…'
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(self.get_display(), provider, 600)
        self.add_css_class('gate-window')
        self.page_title = short_label('Devices & Settings', css_classes=['device-title'], max_width_chars=48)
        header = Gtk.HeaderBar()
        header.set_title_widget(self.page_title)
        self.set_titlebar(header)
        self.run_link = self.button('View run', self.open_run)
        self.run_link.add_css_class('suggested-action')
        self.run_link.set_visible(False)
        header.pack_end(self.run_link)
        layout = Gtk.Box()
        self.set_child(layout)
        sidebar = column(width_request=224, css_classes=['gate-rail'])
        layout.append(sidebar)
        header.pack_start(self.icon_button('sidebar-show-symbolic', 'Toggle sidebar',
                                          lambda: sidebar.set_visible(not sidebar.get_visible())))
        brand = Gtk.Box(spacing=12)
        brand.append(Gtk.Image(paintable=illustration('brand'), pixel_size=36))
        brand_text = column(spacing=1, valign=Gtk.Align.CENTER)
        brand_text.append(self.label('GATE', 'gate-brand'))
        brand_text.append(self.label('Bench Automation', 'gate-brand-sub'))
        brand.append(brand_text)
        sidebar.append(inset(brand, 20, 18))
        self.new_experiment_button = self.button('New experiment', self.new_experiment)
        self.new_experiment_button.set_child(icon_text('list-add-symbolic', 'New experiment'))
        self.new_experiment_button.add_css_class('rail-primary')
        sidebar.append(inset(self.new_experiment_button, 0, 12))
        sidebar.append(self.label('Workspace', 'sidebar-heading'))
        navigation_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        sidebar.append(navigation_scroll)
        self.navigation = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.navigation.connect('row-selected', self.select_page)
        self.navigation.set_header_func(self.navigation_header)
        navigation_scroll.set_child(self.navigation)
        self.service_link = Gtk.ToggleButton()
        self.service_link.set_child(icon_text('preferences-system-symbolic', 'Service & API'))
        self.service_link.connect('toggled', self.show_service)
        sidebar.append(inset(self.service_link, 12, 14))
        sidebar.append(Gtk.Separator())
        health = column(spacing=5)
        self.health = self.label('Connecting…', 'device-title')
        self.health_detail = self.label('', 'rail-detail')
        health.append(self.health)
        health.append(self.health_detail)
        sidebar.append(inset(health, 18, 22))
        main = column(hexpand=True)
        layout.append(main)
        self.notice = Gtk.Box(spacing=12, css_classes=['gate-notice'], visible=False)
        self.message = self.label('')
        self.message.set_hexpand(True)
        self.notice.append(self.message)
        self.notice.append(self.icon_button('window-close-symbolic', 'Dismiss', lambda: self.notify('')))
        main.append(self.notice)
        self.pages = Gtk.Stack(hexpand=True, vexpand=True)
        main.append(self.pages)
        self.experiment_definitions = {}
        self.experiment_pages = {}
        self.experiment_rows = {}
        self.experiment_views = {}
        outer = self.add_page('devices')
        self.devices_navigation = self.navigation_row('devices', 'Instruments', 'computer-symbolic')
        self.devices_navigation.page_title = 'Devices & Settings'
        self.navigation.select_row(self.devices_navigation)
        self.render_experiments({'buck_converter': BUCK_CONVERTER})
        self.build_bench(outer)
        for name, shortcut, callback in [('find', '<Control>f', self.find_device),
                                         ('new', '<Control>n', self.new_experiment),
                                         ('settings', '<Control>comma', lambda: self.service_link.set_active(True))]:
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda *_, fn=callback: fn())
            self.add_action(action)
            application.set_accels_for_action('win.' + name, [shortcut])
        outer = self.add_page('service')
        outer.append(self.label('Service & API', 'settings-title'))
        _, service = self.section('Background Service', 'Acquisition and agent access continue when this window is closed.', outer)
        self.service_status = self.label('Checking…', 'dim-label')
        actions = Gtk.Box(spacing=6)
        self.service_buttons = {}
        for action in ('start', 'stop', 'restart'):
            button = self.button(action.title(), lambda action=action: self.service_action(action))
            actions.append(button)
            self.service_buttons[action] = button
        service.append(self.setting_row('GATE service', self.service_status, actions))
        self.status = self.label('Connecting…', 'dim-label')
        service.append(self.setting_row('Acquisition', self.status))
        row = Gtk.Box(spacing=8)
        self.interval = Gtk.SpinButton.new_with_range(.1, 60, .1)
        self.interval.set_digits(1)
        self.interval.set_value(1)
        self.interval.connect('value-changed', self.interval_changed)
        row.append(self.interval)
        self.apply_interval = self.button('Apply', lambda: self.command('settings', interval=self.interval.get_value()))
        row.append(self.apply_interval)
        service.append(self.setting_row('Acquisition interval', self.label('Seconds between host polling cycles', 'dim-label'), row))
        _, agent = self.section('Agent Access', 'Agents control instruments and coordinate logging through the local API.', outer)
        self.api = self.label('Waiting for service…', 'dim-label')
        self.api.set_selectable(True)
        agent.append(self.setting_row('Control API', self.api))
        guide = documentation('AGENT_INSTRUMENT_GUIDE.md')
        agent.append(self.setting_row('Instrument guide', self.label('Connection, measurement and logging commands', 'dim-label'),
                     self.button('Open', lambda: Gio.AppInfo.launch_default_for_uri(Path(guide).as_uri(), None))))
        self.connect('close-request', self.on_close)
        # Show remembered devices even if the service was stopped before opening settings.
        profile = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home()/'.config'))) / 'gate/devices.json'
        try:
            saved = json.loads(profile.read_text())
            self.render_experiments(saved.get('experiments', {'buck_converter': BUCK_CONVERTER}))
            self.render_devices(dict(instruments=[], configured_resources=saved.get('resources', []),
                                     saved_devices=saved.get('devices', {}), connections=saved.get('connections', {}),
                                     instrument_profiles=saved.get('instrument_profiles', {})))
        except (OSError, ValueError, TypeError):
            pass
        if not self.view_state:
            self.render_devices(dict(instruments=[]))
        self.update_sensitivity()
        self.timer = GLib.timeout_add(1000, self.refresh)
        self.refresh()

    def open_run(self):
        identity = (self.view_state.get('experiment_run') or {}).get('experiment')
        if identity in self.experiment_rows:
            self.navigation.select_row(self.experiment_rows[identity])
            view = self.experiment_views[identity]
            view.tabs.set_current_page(view.tabs.page_num(view.run_page))

    def find_device(self):
        self.navigation.select_row(self.devices_navigation)
        self.search.grab_focus()
        self.search.select_region(0, -1)

    def add_page(self, name):
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        outer = inset(column(spacing=22))
        scroll.set_child(outer)
        self.pages.add_named(scroll, name)
        return outer

    def show_service(self, button):
        if button.get_active():
            self.navigation.unselect_all()
            self.pages.set_visible_child_name('service')
            self.page_title.set_text('Service & API')
            self.set_title('GATE · Service & API')
        elif not self.navigation.get_selected_row():
            self.navigation.select_row(self.devices_navigation)

    def build_bench(self, outer):
        toolbar = Gtk.Box(spacing=10)
        title = self.label('Instruments', 'settings-title')
        title.set_hexpand(True)
        toolbar.append(title)
        scan = self.button('Scan USB', lambda: self.command('scan'))
        scan.set_child(icon_text('view-refresh-symbolic', 'Scan USB'))
        scan.set_tooltip_text('Find USBTMC instruments and Hantek meters')
        toolbar.append(scan)
        add = Gtk.MenuButton(valign=Gtk.Align.CENTER, css_classes=['gate-add'])
        add.set_child(icon_text('list-add-symbolic', 'Add instrument'))
        add.get_first_child().add_css_class('suggested-action')
        popup = Gtk.Popover()
        choices = column(spacing=4)
        popup.set_child(choices)
        add.set_popover(popup)
        toolbar.append(add)
        outer.append(toolbar)
        self.section_controls = [scan, add]
        for kind, title in [('TMC', 'USBTMC'), ('USB', 'USB meter or supply'),
                            ('Serial', 'Serial port'), ('Network', 'Network · TCP')]:
            def choose(kind=kind):
                popup.popdown()
                self.edit_connection(kind)
            option = self.button(title, choose)
            option.add_css_class('flat')
            choices.append(option)
        choices.append(Gtk.Separator())
        self.demo_button = self.button('Add demo instruments', lambda: (popup.popdown(), self.command('demo')))
        self.demo_button.add_css_class('flat')
        choices.append(self.demo_button)

        stats = Gtk.Box(css_classes=['gate-surface'])
        self.numbers = {}
        for label in ('Connected', 'Poll interval', 'Last cycle'):
            if self.numbers:
                stats.append(inset(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), 16, 0))
            cell = column(spacing=5, hexpand=True, css_classes=['gate-metric'])
            cell.append(self.label(label, 'gate-caption'))
            value = self.label('—', 'gate-number')
            self.numbers[label] = value
            cell.append(value)
            stats.append(cell)
        self.budget = Gtk.ProgressBar(width_request=96, valign=Gtk.Align.CENTER)
        self.budget.set_tooltip_text('Time spent acquiring the last cycle as a fraction of the polling interval')
        stats.append(inset(self.budget, 0, 18))
        outer.append(stats)

        filters = Gtk.Box(spacing=10)
        self.search = Gtk.SearchEntry(hexpand=True, placeholder_text='Search instruments, models or addresses')
        self.search.connect('search-changed', self.filter_devices)
        self.search.set_tooltip_text('Find instrument (Ctrl+F)')
        self.new_experiment_button.set_tooltip_text('New experiment (Ctrl+N)')
        self.service_link.set_tooltip_text('Service & API (Ctrl+,)')
        filters.append(self.search)
        self.filter = Gtk.DropDown.new_from_strings(['All instruments', 'Connected', 'Disconnected', 'Saved profiles', 'Simulated'])
        self.filter.update_property([Gtk.AccessibleProperty.LABEL], ['Filter instruments'])
        self.filter.connect('notify::selected', self.filter_devices)
        filters.append(self.filter)
        inventory = column(spacing=12)
        inventory.append(filters)
        outer.append(inventory)
        sheet = column(css_classes=['gate-surface', 'gate-inventory'])
        inventory.append(sheet)
        self.sections = {}
        for kind in ('TMC', 'USB', 'Serial', 'Network', 'Demo', 'Saved'):
            rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            sheet.append(rows)
            self.sections[kind] = rows
        self.empty = self.label('', 'dim-label')
        self.empty.set_halign(Gtk.Align.CENTER)
        sheet.append(inset(self.empty, 36, 20))
        self.search_keys = {}
        self.device_rows = {}
        self.offline_link = self.button('Open service settings', lambda: self.service_link.set_active(True))
        self.offline_link.set_halign(Gtk.Align.START)
        self.offline_link.set_visible(False)
        inventory.append(self.offline_link)

    def filter_devices(self, *_):
        term = self.search.get_text().strip().casefold()
        mode = self.filter.get_selected()
        last = None
        for key, row in self.device_rows.items():
            kind = self.row_kinds[key]
            match = (True, key in self.connected, key not in self.connected and kind != 'Saved',
                     kind == 'Saved', kind == 'Demo')[mode]
            row.set_visible(match and term in self.search_keys.get(key, ''))
            row.remove_css_class('last')
            if row.get_visible():
                last = row
        if last:
            last.add_css_class('last')
        self.empty.set_visible(last is None)
        self.empty.set_text('No matching instruments. Try a different search or filter.' if term or mode else
                            'Scan USB or add an instrument to set up your bench.' if self.online else
                            'Start the background service to connect instruments.')

    def update_health(self, state):
        interval = state.get('interval_s')
        duration = state.get('cycle_duration_ms') if self.online else None
        overrun = self.online and state.get('overrun', False)
        run = state.get('experiment_run') or {}
        running = self.online and run.get('state') == 'running'
        self.run_link.set_visible(running and run.get('experiment') in self.experiment_rows)
        if running:
            self.run_link.set_label(f"View run  ·  {run['completed_points']}/{run['total_points']}")
            self.run_link.set_tooltip_text(run['name'])
        self.health.set_text('●  ' + ('Service offline' if not self.online else
                             'Recording' if state.get('recording') else 'Service online'))
        self.health_detail.set_text('Open Service & API' if not self.online else
                                    'Polling overrun' if overrun else f'{len(self.connected)} connected')
        if self.online:
            self.health.add_css_class('online')
        else:
            self.health.remove_css_class('online')
        self.offline_link.set_visible(not self.online)
        self.numbers['Connected'].set_text(str(len(self.connected)))
        self.numbers['Poll interval'].set_text(f'{interval:g} s' if interval else '—')
        self.numbers['Last cycle'].set_text(f'{duration:.0f} ms' if duration is not None else '—')
        self.budget.set_fraction(min(1., duration/1000/interval) if duration and interval else 0)
        for widget in (self.budget, self.numbers['Last cycle']):
            if overrun:
                widget.add_css_class('gate-warning')
            else:
                widget.remove_css_class('gate-warning')

    def new_experiment(self):
        from gate.experiment_editor import ExperimentEditor
        dialog = ExperimentEditor(self)
        dialog.present()
        return dialog

    def edit_experiment(self, definition, duplicate=False):
        from gate.experiment_editor import ExperimentEditor
        dialog = ExperimentEditor(self, existing=definition, duplicate=duplicate)
        dialog.present()
        return dialog

    def delete_experiment(self, definition):
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True,
            text=f"Delete “{definition['name']}”?",
            secondary_text='This removes the saved experiment definition. Past run data and reports on disk are kept.',
        )
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        delete_btn = dialog.add_button('Delete experiment', Gtk.ResponseType.ACCEPT)
        delete_btn.add_css_class('destructive-action')
        dialog.set_default_response(Gtk.ResponseType.CANCEL)

        def reply(dlg, response):
            dlg.destroy()
            if response == Gtk.ResponseType.ACCEPT:
                self.command('delete_experiment', experiment=definition['id'])

        dialog.connect('response', reply)
        dialog.present()
        return dialog

    def navigation_header(self, row, previous):
        row.set_header(self.label('Experiments', 'sidebar-heading')
                       if row.page != 'devices' and previous and previous.page == 'devices' else None)

    def navigation_row(self, page, title, icon):
        row = Gtk.ListBoxRow()
        row.page = page
        row.page_title = title
        content = Gtk.Box(spacing=12)
        content.append(Gtk.Image.new_from_icon_name(icon))
        label = self.label(title)
        label.set_max_width_chars(18)
        label.set_hexpand(True)
        row.set_tooltip_text(title)
        content.append(label)
        row.set_child(content)
        self.navigation.append(row)
        return row

    def select_page(self, navigation, row):
        if row is None:
            return
        self.service_link.set_active(False)
        self.pages.set_visible_child_name(row.page)
        self.page_title.set_text(row.page_title)
        self.set_title('GATE · ' + row.page_title)

    def experiment_page(self, definition):
        content = column(spacing=10, margin_top=20, margin_start=28, margin_end=28)
        header_row = Gtk.Box(spacing=10)
        heading = short_label(definition['name'], css_classes=['settings-title'], hexpand=True)
        heading.set_tooltip_text(definition['name'])
        header_row.append(heading)

        edit_btn = self.button('Edit…', lambda d=definition: self.edit_experiment(d))
        edit_btn.set_child(icon_text('document-edit-symbolic', 'Edit'))
        edit_btn.set_tooltip_text('Edit experiment setup, equipment, wiring and tests')
        header_row.append(edit_btn)

        more_btn = Gtk.MenuButton(valign=Gtk.Align.CENTER, icon_name='view-more-symbolic')
        more_btn.set_tooltip_text('More experiment actions')
        more_btn.update_property([Gtk.AccessibleProperty.LABEL], ['More experiment actions'])
        more_pop = Gtk.Popover()
        more_box = column(spacing=4)
        dup_btn = self.button('Duplicate experiment…', lambda d=definition: (more_pop.popdown(), self.edit_experiment(d, duplicate=True)))
        dup_btn.add_css_class('flat')
        del_btn = self.button('Delete experiment…', lambda d=definition: (more_pop.popdown(), self.delete_experiment(d)))
        del_btn.add_css_class('flat')
        more_box.append(dup_btn)
        more_box.append(Gtk.Separator())
        more_box.append(del_btn)
        more_pop.set_child(more_box)
        more_btn.set_popover(more_pop)
        header_row.append(more_btn)
        content.append(header_row)

        from gate.experiment_view import ExperimentView
        view = ExperimentView(self, definition)
        view.experiment_action_buttons = [edit_btn, more_btn]
        content.append(view)
        self.experiment_views[definition['id']] = view
        return content

    def render_experiments(self, definitions):
        # Preserve navigation selection and scroll positions on routine polling.
        if definitions == self.experiment_definitions:
            return
        selected_row = self.navigation.get_selected_row()
        selected_page = selected_row.page if selected_row else 'devices'
        for identity in list(self.experiment_pages):
            if identity not in definitions or definitions[identity] != self.experiment_definitions[identity]:
                row = self.experiment_rows.pop(identity)
                selected = self.navigation.get_selected_row() == row
                self.navigation.remove(row)
                self.pages.remove(self.experiment_pages.pop(identity))
                self.experiment_views.pop(identity, None)
                if selected:
                    self.navigation.select_row(self.devices_navigation)
        for identity, definition in definitions.items():
            if identity in self.experiment_pages:
                continue
            page_name = 'experiment:' + identity
            page = self.experiment_page(definition)
            self.pages.add_named(page, page_name)
            row = self.navigation_row(page_name, definition['name'], 'applications-science-symbolic')
            self.experiment_pages[identity] = page
            self.experiment_rows[identity] = row
        for row in self.experiment_rows.values():
            if row.page == selected_page:
                self.navigation.select_row(row)
        self.experiment_definitions = json.loads(json.dumps(definitions))

    def label(self, text, css=None):
        label = Gtk.Label(label=text, xalign=0, wrap=True)
        label.set_max_width_chars(66)
        if css:
            label.add_css_class(css)
        return label

    def button(self, text, callback):
        button = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
        button.connect('clicked', lambda *_: callback())
        return button

    def section(self, title, subtitle, outer):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        heading = Gtk.Box(spacing=12)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        text.append(self.label(title, 'section-title'))
        if subtitle:
            text.append(self.label(subtitle, 'dim-label'))
        heading.append(text)
        box.append(heading)
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, show_separators=True)
        rows.add_css_class('settings-list')
        box.append(rows)
        outer.append(box)
        return heading, rows

    def setting_row(self, title, subtitle, actions=None):
        row = Gtk.Box(spacing=16)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, hexpand=True)
        title_label = self.label(title, 'device-title')
        text.append(title_label)
        text.append(subtitle)
        row.append(text)
        if actions:
            row.append(actions)
        return row

    def notify(self, text):
        self.message.set_text(text)
        self.notice.set_visible(bool(text))

    def interval_changed(self, *args):
        if not self.syncing:
            self.interval_dirty = True

    def run_systemctl(self, arguments, callback):
        try:
            process = Gio.Subprocess.new(['systemctl', '--user', *arguments],
                         Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
            def finished(process, result):
                try:
                    _, stdout, stderr = process.communicate_utf8_finish(result)
                    callback(process.get_successful(), stdout.strip(), stderr.strip())
                except Exception as exc:
                    callback(False, '', str(exc))
            process.communicate_utf8_async(None, None, finished)
        except Exception as exc:
            callback(False, '', str(exc))

    def service_action(self, action):
        self.service_busy = True
        self.update_sensitivity()
        self.notify(dict(start='Starting', stop='Stopping', restart='Restarting')[action] + ' background service…')
        def finished(ok, output, error):
            self.service_busy = False
            if self.closed:
                return
            self.notify(f'Background service {dict(start="started", stop="stopped", restart="restarted")[action]}.' if ok
                        else f'Unable to {action} service: {error or output}')
            self.refresh()
        self.run_systemctl([action, 'gate.service'], finished)

    def update_sensitivity(self):
        for action, button in self.service_buttons.items():
            button.set_sensitive(not self.service_busy and (action == 'restart' or
                                 (not self.online if action == 'start' else self.online or self.service_state in ('active', 'activating'))))
        for button in self.section_controls + [self.demo_button]:
            button.set_sensitive(self.online and not self.service_busy)
        for button in [self.apply_interval, self.interval]:
            button.set_sensitive(self.online and not self.service_busy and not self.view_state.get('recording'))
            button.set_tooltip_text('Stop recording before changing the interval' if self.view_state.get('recording') else None)
        for actions in self.device_actions.values():
            actions.set_sensitive(self.online and not self.service_busy)

    def on_close(self, *args):
        self.closed = True
        GLib.source_remove(self.timer)
        return False

    def bus_call(self, method, payload, callback):
        try:
            connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            params = GLib.Variant('(s)', (json.dumps(payload),)) if payload is not None else None
            def finished(conn, result):
                try:
                    value = json.loads(conn.call_finish(result).unpack()[0])
                except Exception as exc:
                    callback(None, exc)
                    return
                callback(value, None)
            connection.call(BUS, PATH, BUS, method, params, GLib.VariantType.new('(s)'),
                            Gio.DBusCallFlags.NO_AUTO_START, 2000, None, finished)
        except Exception as exc:
            callback(None, exc)

    def command(self, action, on_complete=None, **args):
        request = str(uuid.uuid4())
        self.requests.add(request)
        if on_complete:
            self.request_callbacks[request] = on_complete
        def queued(value, error):
            if self.closed:
                return
            if error:
                self.requests.discard(request)
                self.notify(str(error))
                callback = self.request_callbacks.pop(request, None)
                if callback:
                    callback(dict(state='failed', error=str(error)))
            else:
                if action == 'settings':
                    self.interval_dirty = False
                self.notify('Change queued…')
        self.bus_call('Command', dict(action=action, request=request, **args), queued)

    def icon_button(self, icon, tooltip, callback):
        button = Gtk.Button.new_from_icon_name(icon)
        button.set_valign(Gtk.Align.CENTER)
        button.set_tooltip_text(tooltip)
        button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
        button.connect('clicked', lambda *_: callback())
        return button

    def make_dialog(self, title):
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True, default_width=560,
                            css_classes=['gate-dialog'], use_header_bar=True)
        content = dialog.get_content_area()
        content.set_spacing(12)
        for setter in (content.set_margin_top, content.set_margin_bottom, content.set_margin_start, content.set_margin_end):
            setter(24)
        return dialog, content

    def connection_fields(self, kind, identity, content):
        fields = {}
        url = urlsplit(identity or '')
        def entry(title, value, hint):
            content.append(self.label(title, 'device-title'))
            widget = Gtk.Entry(text=value, placeholder_text=hint, activates_default=True)
            content.append(widget)
            return widget
        if kind == 'Serial':
            fields['path'] = entry('Device path', url.path if identity else '', '/dev/serial/by-id/… or /dev/ttyUSB0')
            content.append(self.label('Baud rate', 'device-title'))
            rates = ['300', '600', '1200', '2400', '4800', '9600', '19200']
            baud = Gtk.DropDown.new_from_strings(rates)
            current = parse_qs(url.query).get('baud', ['9600'])[0]
            baud.set_selected(rates.index(current) if current in rates else 5)
            content.append(baud)
            content.append(self.label('Protocol', 'device-title'))
            protocol = Gtk.DropDown.new_from_strings(['Fluke 45', 'AOIP SN-8310 / PJ-6301', 'TTi PL-P (9600 8N1)'])
            protocol.set_selected({'aoip': 1, 'plp': 2}.get(url.scheme, 0))
            content.append(protocol)
            aoip_options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            content.append(aoip_options)
            serial_options = {}
            options = parse_qs(url.query)
            for key, title, choices, default in (
                    ('bits', 'Data bits', ['8', '7'], '8'),
                    ('parity', 'Parity', ['none', 'even', 'odd'], 'none'),
                    ('stop', 'Stop bits', ['1', '2'], '1'),
                    ('flow', 'Flow control', ['none', 'xonxoff', 'rtscts'], 'none')):
                aoip_options.append(self.label(title, 'device-title'))
                widget = Gtk.DropDown.new_from_strings(choices)
                value = options.get(key, [default])[0]
                widget.set_selected(choices.index(value) if value in choices else 0)
                aoip_options.append(widget)
                serial_options[key] = (widget, choices)
            aoip_options.append(self.label('Reply quiet interval (seconds)', 'device-title'))
            idle = Gtk.SpinButton.new_with_range(.05, 2., .05)
            idle.set_digits(2)
            idle.set_value(float(options.get('idle', ['0.2'])[0]))
            aoip_options.append(idle)
            def protocol_changed(*_):
                aoip_options.set_visible(protocol.get_selected() == 1)
                baud.set_sensitive(protocol.get_selected() != 2)
                if protocol.get_selected() == 2:
                    baud.set_selected(rates.index('9600'))
            protocol_changed()
            protocol.connect('notify::selected', protocol_changed)
            content.append(self.label('Match the instrument settings. Fluke uses 8N1; PL-P uses fixed 9600 8N1. Prefer a stable /dev/serial/by-id/ path.', 'dim-label'))
        elif kind == 'Network':
            fields['host'] = entry('Host or IP address', url.hostname or '', '192.168.1.100')
            fields['port'] = entry('TCP port', str(url.port or 5025), '5025')
            content.append(self.label('Raw text TCP connections; TTi PL-P uses port 9221. Automatic LAN discovery is not available.', 'dim-label'))
        else:
            fields['path'] = entry('USB address' if kind == 'USB' else 'TMC device path', identity or '', 'riden:///dev/ttyUSB1 or hantek://usb/3-1' if kind == 'USB' else '/dev/usbtmc0')
            content.append(self.label('Scan finds USBTMC/Hantek devices. For RD6006 enter riden:///dev/serial/by-id/…?baud=115200&address=1. Serial adapters are not automatically probed.', 'dim-label'))
        def read():
            if kind == 'Serial':
                scheme = ['serial', 'aoip', 'plp'][protocol.get_selected()]
                resource = f"{scheme}://{fields['path'].get_text().strip()}?baud={rates[baud.get_selected()]}"
                if scheme == 'aoip':
                    resource += ''.join(f'&{key}={choices[widget.get_selected()]}' for key, (widget, choices) in serial_options.items())
                    resource += f'&idle={idle.get_value():g}'
            elif kind == 'Network':
                host = fields['host'].get_text().strip()
                if ':' in host and not host.startswith('['):
                    host = f'[{host}]'
                port = int(fields['port'].get_text())
                if not 1 <= port <= 65535:
                    raise ValueError('TCP port must be 1–65535')
                resource = f'tcp://{host}:{port}'
            else:
                resource = fields['path'].get_text().strip()
            resource = validate_resource(resource)
            if communication_type(resource) != kind:
                raise ValueError(f'Enter a {kind} connection address')
            return resource
        return read

    def edit_connection(self, kind, identity=None):
        dialog, content = self.make_dialog('Connection Settings' if identity else f'Add {kind} Instrument')
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Save & Connect' if identity else 'Add Instrument', Gtk.ResponseType.ACCEPT).add_css_class('suggested-action')
        read = self.connection_fields(kind, identity, content)
        error = self.label('', 'error')
        content.append(error)
        def response(dialog, response):
            if response == Gtk.ResponseType.ACCEPT:
                try:
                    resource = read()
                except ValueError as exc:
                    error.set_text(str(exc))
                    return
                self.command('edit_device', instrument=identity, resource=resource) if identity else self.command('connect', resource=resource)
            dialog.destroy()
        dialog.connect('response', response)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        dialog.present()
        return dialog

    def connection_toggle(self, resource):
        if resource in self.connected:
            self.command('disconnect', instrument=resource, forget=False)
        elif resource.startswith('demo:'):
            self.command('demo')
        else:
            self.command('connect', resource=resource)

    def profile_for(self, resource):
        connection = self.view_state.get('connections', {}).get(resource, {})
        key = connection.get('instrument') or resource
        profile = self.view_state.get('instrument_profiles', {}).get(key)
        return key, profile

    def device_settings(self, resource):
        key, profile = self.profile_for(resource)
        dialog, content = self.make_dialog('Device Settings')
        dialog.add_button('Close', Gtk.ResponseType.CLOSE)
        dialog.connect('response', lambda dialog, _: dialog.destroy())
        tabs = Gtk.Notebook()
        content.append(tabs)
        connection_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16)
        tabs.append_page(connection_page, Gtk.Label(label='Connection'))
        if resource in self.view_state.get('configured_resources', []) and not resource.startswith('demo:'):
            read = self.connection_fields(communication_type(resource), resource, connection_page)
            error = self.label('', 'error')
            connection_page.append(error)
            def save_connection():
                try:
                    replacement = read()
                except ValueError as exc:
                    error.set_text(str(exc))
                    return
                self.command('edit_device', instrument=resource, resource=replacement)
                dialog.destroy()
            connection_page.append(self.button('Save Connection & Connect', save_connection))
            connection_page.append(self.label('Address and communication options apply only to this connection. Instrument settings are matched after identification.', 'dim-label'))
        else:
            connection_page.append(self.label('No physical connection settings. Add a connection in TMC, Serial or Network to identify an instrument.', 'dim-label'))
        instrument_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16)
        tabs.append_page(instrument_page, Gtk.Label(label='Instrument'))
        if profile:
            instrument_page.append(self.label(f"{profile['type']} · Serial: {profile.get('serial') or 'Unavailable (connection-local identity)'}", 'dim-label'))
            instrument_page.append(self.label('Instrument name', 'device-title'))
            name = Gtk.Entry(text=profile.get('name', ''), placeholder_text='Use model name', max_length=80)
            instrument_page.append(name)
            functions = profile.get('functions', [])
            channel_labels = {item['id']: item['label'] for item in profile.get('channels', [])}
            function_selectors = {}
            saved = profile.get('settings', {})
            for channel in dict.fromkeys(item.get('instrument_channel', 'primary') for item in functions):
                channel_functions = [item for item in functions if item.get('instrument_channel', 'primary') == channel]
                instrument_page.append(self.label(channel_labels.get(channel, channel.title())+' function', 'device-title'))
                selected = saved.get('channel_functions', {}).get(channel, saved.get('function'))
                selector = Gtk.DropDown.new_from_strings(['Keep current channel function'] + [item['label'] for item in channel_functions])
                selector.set_selected(next((index+1 for index, item in enumerate(channel_functions) if item['id'] == selected), 0))
                instrument_page.append(selector)
                function_selectors[channel] = (channel_functions, selector)
            range_selectors = {}
            range_rows = []
            controls = profile.get('range_controls', [])
            saved_ranges = profile.get('settings', {}).get('ranges', {})
            for control in controls:
                row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
                row.append(self.label(control['label']+' range', 'device-title'))
                selector = Gtk.DropDown.new_from_strings(['Keep instrument range'] + [option['label'] for option in control['options']])
                selector.set_selected(next((index+1 for index, option in enumerate(control['options'])
                                            if option['id'] == saved_ranges.get(control['id'])), 0))
                row.append(selector)
                instrument_page.append(row)
                range_selectors[control['id']] = (control, selector)
                range_rows.append((control, row))
            if controls:
                hint = self.label('Saved ranges apply when their measurement function is selected. Keep instrument range removes the saved override.', 'dim-label')
                instrument_page.append(hint)
                def show_ranges(*_):
                    card = next((item for item in self.view_state.get('instruments', []) if item['id'] == key), {})
                    active = dict(card.get('current_functions', {'primary': card.get('current_function')}))
                    for channel, (channel_functions, selector) in function_selectors.items():
                        index = selector.get_selected()
                        if index:
                            active[channel] = channel_functions[index-1]['id']
                    for control, row in range_rows:
                        row.set_visible(control.get('function') is None or control['function'] == active.get(control.get('instrument_channel', 'primary')))
                for _, selector in function_selectors.values():
                    selector.connect('notify::selected', show_ranges)
                show_ranges()
            else:
                instrument_page.append(self.label(profile.get('range_unavailable_reason') or 'This driver has no selectable measurement ranges.', 'dim-label'))
            instrument_page.append(self.label('Names, saved functions and ranges follow this instrument across all connections and are reapplied when it connects.', 'dim-label'))
            def save_instrument():
                settings = dict(profile.get('settings', {}))
                settings.pop('function', None)
                settings.pop('channel_functions', None)
                ranges = dict(settings.get('ranges', {}))
                for identity, (control, selector) in range_selectors.items():
                    range_index = selector.get_selected()
                    if range_index:
                        ranges[identity] = control['options'][range_index-1]['id']
                    else:
                        ranges.pop(identity, None)
                if ranges:
                    settings['ranges'] = ranges
                else:
                    settings.pop('ranges', None)
                def group(item):
                    exclusive = item.get('exclusive_group') or ('primary' if item.get('configurable') else None)
                    return (item.get('instrument_channel', 'primary'), exclusive) if exclusive else None
                catalog = {item['id']:item for item in functions}
                for channel, (channel_functions, selector) in function_selectors.items():
                    index = selector.get_selected()
                    if index:
                        chosen = channel_functions[index-1]
                        if len(function_selectors) == 1 and channel == 'primary':
                            settings['function'] = chosen['id']
                        else:
                            settings.setdefault('channel_functions', {})[channel] = chosen['id']
                        chosen_group = group(chosen)
                        shown = settings.get('display_functions')
                        if shown is not None and chosen_group and any(group(catalog.get(identity, {})) == chosen_group for identity in shown):
                            settings['display_functions'] = [identity for identity in shown
                                if group(catalog.get(identity, {})) != chosen_group] + [chosen['id']]
                self.command('instrument_settings', instrument=key, name=name.get_text(), settings=settings)
                dialog.destroy()
            instrument_page.append(self.button('Save Instrument Settings', save_instrument))
            sources = [(identity, item) for identity, item in self.view_state.get('instrument_profiles', {}).items()
                       if identity != key and item['type'] == profile['type']]
            instrument_page.append(self.label('Copy settings from the same instrument type', 'device-title'))
            if sources:
                source = Gtk.DropDown.new_from_strings([f"{item.get('name') or item['model']} · {item.get('serial') or identity}" for identity, item in sources])
                instrument_page.append(source)
                def copy_settings():
                    self.command('copy_settings', instrument=key, source=sources[source.get_selected()][0])
                    dialog.destroy()
                instrument_page.append(self.button('Copy Instrument Settings', copy_settings))
                instrument_page.append(self.label('Copies measurement settings only. Names, serial numbers and connections stay with their instruments.', 'dim-label'))
            else:
                instrument_page.append(self.label('No other saved instrument of this type.', 'dim-label'))
        else:
            instrument_page.append(self.label('Connect first to identify the model and serial number. Instrument settings are kept separately once identified.', 'dim-label'))
        if resource not in self.view_state.get('configured_resources', []):
            tabs.set_current_page(1)
        dialog.present()
        return dialog

    def forget_device(self, resource):
        key, profile = self.profile_for(resource)
        dialog, content = self.make_dialog('Forget Device')
        content.append(self.label('What would you like to forget?', 'section-title'))
        content.append(self.label((profile.get('name') or profile['identity']) if profile else resource, 'device-title'))
        if profile and resource != key:
            content.append(self.label(resource, 'dim-label'))
        content.append(self.label('Remove Connection removes only this address and its communication settings. The instrument name and measurement settings are kept.', 'dim-label'))
        content.append(self.label('Forget Instrument removes its name, measurement settings and all saved connection methods. Recorded data is kept.', 'dim-label'))
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        if resource in self.view_state.get('configured_resources', []):
            dialog.add_button('Remove Connection', 1)
        if profile:
            dialog.add_button('Forget Instrument', 2).add_css_class('destructive-action')
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        def response(dialog, response):
            if response == 1:
                self.command('forget', instrument=key, resource=resource, scope='connection')
            elif response == 2:
                self.command('forget', instrument=key, scope='instrument')
            dialog.destroy()
        dialog.connect('response', response)
        dialog.present()
        return dialog

    def render_devices(self, state):
        self.view_state = state
        profiles = state.get('instrument_profiles', {})
        connections = state.get('connections', {})
        live = {device.get('resource', device['id']): device for device in state['instruments']}
        self.connected = {resource for resource, device in live.items() if not device['error'] and self.online}
        saved = state.get('saved_devices', {})
        resources = set(live) | set(state.get('configured_resources', []))
        linked = {connection.get('instrument') for connection in connections.values()}
        orphans = set(profiles) - linked - {device['id'] for device in live.values()}
        resources |= orphans
        def kind_for(key):
            return 'Saved' if key in orphans and not key.startswith('demo:') else communication_type(key)
        order = list(self.sections)
        ids = sorted(resources, key=lambda key: (order.index(kind_for(key)), key))
        if ids != self.ids or self.row_kinds != {key: kind_for(key) for key in ids}:
            for rows in self.sections.values():
                while rows.get_first_child():
                    rows.remove(rows.get_first_child())
            self.labels, self.titles, self.device_actions, self.connect_buttons = {}, {}, {}, {}
            self.device_rows, self.search_keys, self.art, self.latency, self.cat_slots = {}, {}, {}, {}, {}
            for resource in ids:
                kind = kind_for(resource)
                body = Gtk.Box(spacing=14)
                image = Gtk.Image(pixel_size=42)
                self.art[resource] = image
                body.append(image)
                details = column(spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
                body.append(details)
                headline = Gtk.Box(spacing=8)
                self.titles[resource] = short_label(css_classes=['device-title'])
                headline.append(self.titles[resource])
                cat_slot = Gtk.Box(valign=Gtk.Align.CENTER)
                self.cat_slots[resource] = cat_slot
                headline.append(cat_slot)
                headline.append(self.label(kind, 'gate-transport'))
                details.append(headline)
                if resource not in orphans:
                    address = short_label(resource, css_classes=['gate-caption'])
                    address.set_tooltip_text(resource)
                    address.set_selectable(True)
                    details.append(address)
                status = column(spacing=4, valign=Gtk.Align.CENTER)
                self.labels[resource] = short_label(max_width_chars=23, width_chars=18)
                status.append(self.labels[resource])
                self.latency[resource] = short_label(css_classes=['gate-caption'], max_width_chars=24)
                status.append(self.latency[resource])
                body.append(status)
                actions = Gtk.Box(spacing=4)
                toggle = self.icon_button('media-playback-start-symbolic', 'Connect', lambda resource=resource: self.connection_toggle(resource))
                connection_action = Gtk.Box(spacing=6)
                connection_action.append(Gtk.Image.new_from_icon_name('media-playback-start-symbolic'))
                connection_action.append(Gtk.Label(label='Connect'))
                toggle.set_child(connection_action)
                toggle.set_visible(resource not in orphans)
                actions.append(toggle)
                self.connect_buttons[resource] = toggle
                actions.append(self.icon_button('emblem-system-symbolic', 'Device settings', lambda resource=resource: self.device_settings(resource)))
                actions.append(self.icon_button('user-trash-symbolic', 'Forget…', lambda resource=resource: self.forget_device(resource)))
                self.device_actions[resource] = actions
                for button in (toggle.get_next_sibling(), actions.get_last_child()):
                    button.add_css_class('flat')
                body.append(actions)
                row = Gtk.ListBoxRow(child=body, activatable=False, selectable=False)
                self.device_rows[resource] = row
                self.sections[kind].append(row)
            self.ids = ids
            self.row_kinds = {key: kind_for(key) for key in ids}
        for resource in ids:
            device = live.get(resource)
            key, profile = self.profile_for(resource)
            name = (profile.get('name') or profile['identity']) if profile else (device or saved.get(resource, {})).get('name', 'Saved instrument')
            category = (device or profile or saved.get(resource, {})).get('category', '')
            self.art[resource].set_from_paintable(illustration(category))
            cat_slot = self.cat_slots[resource]
            while cat_slot.get_first_child():
                cat_slot.remove(cat_slot.get_first_child())
            if category:
                cat_slot.append(category_pill(category))
            title = name if (profile or {}).get('name') else display_name(name)
            self.titles[resource].set_text(title)
            self.titles[resource].set_tooltip_text((profile or {}).get('identity') or name)
            self.search_keys[resource] = ' '.join([title, name, resource, category.replace('_', ' '),
                kind_for(resource), (profile or {}).get('identity', ''), (device or {}).get('device_type') or '']).casefold()
            button = self.connect_buttons[resource]
            connected = resource in self.connected
            title = 'Disconnect' if connected else 'Connect'
            action = button.get_child()
            action.get_first_child().set_from_icon_name('media-playback-stop-symbolic' if connected else 'media-playback-start-symbolic')
            action.get_last_child().set_text(title)
            button.set_tooltip_text(title)
            button.update_property([Gtk.AccessibleProperty.LABEL], [title])
            label = self.labels[resource]
            detail = self.latency[resource]
            if not self.online:
                text = 'Service offline'
            elif resource in orphans:
                text = 'Saved profile'
            elif not device:
                text = 'Disconnected'
            elif device['error']:
                text = 'Disconnected'
            else:
                text = 'Demo' if device['simulated'] else 'Connected'
            label.set_text(('●  ' if connected else '○  ') + text)
            if connected:
                label.add_css_class('gate-good')
            else:
                label.remove_css_class('gate-good')
            info = category.replace('_', ' ').capitalize()
            if connected and device.get('read_duration_ms') is not None:
                ms = device['read_duration_ms']
                info += ' · <1 ms' if ms < 1 else f' · {ms:.0f} ms'
            if resource in orphans:
                info = profile.get('serial') or profile.get('type', '')
            if self.online and device and device['error']:
                info = device['error']
            detail.set_text(info)
            detail.set_tooltip_text(info)
            detail.set_visible(bool(info))
        self.filter_devices()
        self.update_health(state)

    def refresh(self):
        if self.closed:
            return False
        # systemctl needs a subprocess. D-Bus already tells the rest of the
        # desktop whether acquisition is available.
        if not self.service_check_pending and (self.service_link.get_active() or not self.online):
            self.service_check_pending = True
            def checked(ok, output, error):
                self.service_check_pending = False
                if self.closed:
                    return
                self.service_state = output if ok else 'unavailable'
                self.service_status.set_text(f'{self.service_state.title()} · ' + ('Agent service available' if self.online else 'Agent service offline'))
                self.update_sensitivity()
            self.run_systemctl(['show', 'gate.service', '--property=ActiveState', '--value'], checked)
        if self.pending:
            return True
        self.pending = True
        def updated(state, error):
            self.pending = False
            if self.closed:
                return
            self.online = error is None
            self.experiments_supported = error is None and 'experiments' in state
            if error:
                self.status.set_text('Offline · Start the background service to manage devices')
                self.api.set_text('Offline')
                for request in list(self.request_callbacks):
                    callback = self.request_callbacks.pop(request)
                    self.requests.discard(request)
                    callback(dict(state='failed', error='The background service is unavailable. Check its status in Service & API and try again.'))
                self.render_devices(self.view_state or dict(instruments=[]))
                for view in self.experiment_views.values():
                    view.offline()
            else:
                self.status.set_text(state['status'] + (' · Recording active' if state['recording'] else ''))
                if not self.interval_dirty:
                    self.syncing = True
                    self.interval.set_value(state.get('interval_s', 1))
                    self.syncing = False
                control = state.get('control_api')
                self.api.set_text(f"{control['url']}\nPrivate local token · Advanced commands {'enabled' if control['allow_raw'] else 'disabled'}" if control else 'Disabled')
                self.render_experiments(state.get('experiments', {}))
                self.render_devices(state)
                for view in self.experiment_views.values():
                    view.update(state)
                for request in list(self.requests):
                    result = state.get('commands', {}).get(request, {})
                    if result.get('state') in ('succeeded', 'failed'):
                        self.requests.discard(request)
                        self.notify(result.get('error', 'Changes applied.'))
                        callback = self.request_callbacks.pop(request, None)
                        if callback:
                            callback(result)
            self.update_sensitivity()
        self.bus_call('Snapshot', None, updated)
        return True


def launch():
    app = Gtk.Application(application_id=BUS+'.App')
    app.connect('activate', lambda app: Window(app).present())
    app.run(None)
