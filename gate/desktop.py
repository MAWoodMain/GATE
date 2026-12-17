"""Shared desktop design system, adaptive CSS and precision-instrument artwork."""
from functools import lru_cache
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib, Pango

CSS = b'''
/* -- Core window & dialog surfaces (dark & light adaptive) --------------- */

.gate-window,
.gate-dialog,
.gate-dialog > box,
.gate-dialog .dialog-vbox,
.creator {
  background-color: @theme_bg_color;
  color: @theme_fg_color;
}

.gate-window headerbar,
.gate-dialog headerbar {
  box-shadow: none;
  border-bottom: 1px solid alpha(@theme_fg_color, 0.08);
}

.gate-window button,
.gate-dialog button {
  border-radius: 8px;
  transition: background-color 140ms ease, border-color 140ms ease;
}

.gate-window > box button:not(.flat) {
  padding: 7px 13px;
}

.gate-window button.suggested-action,
.gate-dialog button.suggested-action {
  background-color: #0d9488;
  background-image: none;
  color: #ffffff;
  border: 1px solid alpha(#ffffff, 0.14);
  text-shadow: none;
  box-shadow: none;
  font-weight: 600;
}

.gate-window button.suggested-action:hover,
.gate-dialog button.suggested-action:hover {
  background-color: #0f766e;
}

.gate-window button.suggested-action:disabled,
.gate-dialog button.suggested-action:disabled {
  opacity: 0.42;
}

.gate-window button.destructive-action,
.gate-dialog button.destructive-action {
  background-color: #dc2626;
  background-image: none;
  color: #ffffff;
  border: 1px solid alpha(#ffffff, 0.12);
  text-shadow: none;
  box-shadow: none;
  font-weight: 600;
}

.gate-window button.destructive-action:hover,
.gate-dialog button.destructive-action:hover {
  background-color: #b91c1c;
}

/* -- Navigation sidebar rail --------------------------------------------- */

.gate-rail {
  background-color: mix(@theme_bg_color, #0b141a, 0.48);
  border-right: 1px solid alpha(@theme_fg_color, 0.09);
  color: @theme_fg_color;
}

.gate-rail list,
.gate-rail viewport {
  background: transparent;
  color: inherit;
}

.gate-rail list {
  padding: 0 10px;
}

.gate-rail row {
  padding: 10px 12px;
  margin-bottom: 2px;
  border-radius: 9px;
}

.gate-rail row:hover {
  background-color: alpha(@theme_fg_color, 0.07);
}

.gate-rail row:selected {
  background-color: alpha(#14b8a6, 0.2);
  box-shadow: inset 3px 0 0 #14b8a6;
  color: mix(@theme_fg_color, #5eead4, 0.65);
}

.gate-rail row label {
  font-weight: 500;
}

.gate-rail row:selected label {
  font-weight: 700;
}

.gate-rail .sidebar-heading {
  color: alpha(@theme_fg_color, 0.52);
  font-size: 0.78em;
  font-weight: 700;
  letter-spacing: 0.7px;
  text-transform: uppercase;
  margin: 18px 10px 6px;
}

.gate-rail > label.sidebar-heading {
  margin-left: 20px;
}

.gate-rail button {
  background-color: alpha(@theme_fg_color, 0.06);
  background-image: none;
  border: 1px solid alpha(@theme_fg_color, 0.12);
  color: @theme_fg_color;
  box-shadow: none;
  text-shadow: none;
  font-weight: 600;
  padding: 8px 12px;
}

.gate-rail button:hover {
  background-color: alpha(@theme_fg_color, 0.12);
}

.gate-rail button:checked {
  background-color: alpha(#14b8a6, 0.2);
  border-color: alpha(#14b8a6, 0.45);
  color: mix(@theme_fg_color, #5eead4, 0.65);
}

.gate-rail button.rail-primary {
  background-color: alpha(#14b8a6, 0.16);
  border-color: alpha(#14b8a6, 0.4);
  color: mix(@theme_fg_color, #5eead4, 0.6);
}

.gate-rail button.rail-primary:hover {
  background-color: alpha(#14b8a6, 0.26);
}

.gate-rail button:disabled {
  opacity: 0.45;
}

.gate-brand {
  font-weight: 800;
  font-size: 19px;
  letter-spacing: 2.2px;
}

.gate-brand-sub {
  font-size: 0.74em;
  opacity: 0.55;
  letter-spacing: 0.4px;
}

.gate-rail .rail-detail {
  opacity: 0.62;
  font-size: 0.86em;
}

.gate-rail .online {
  color: mix(@theme_fg_color, #34d399, 0.8);
}

.gate-rail separator {
  background-color: alpha(@theme_fg_color, 0.09);
}

/* -- Typography & cards -------------------------------------------------- */

.settings-title {
  font-size: 1.75em;
  font-weight: 800;
  letter-spacing: -0.4px;
}

.section-title {
  font-size: 1.08em;
  font-weight: 700;
}

.device-title {
  font-weight: 650;
}

.gate-caption {
  font-size: 0.88em;
  opacity: 0.68;
}

.gate-mono {
  font-family: monospace;
  font-feature-settings: "tnum" 1;
}

.settings-list,
.gate-surface {
  background-color: mix(@theme_base_color, @theme_bg_color, 0.35);
  color: @theme_fg_color;
  border-radius: 12px;
  border: 1px solid alpha(@theme_fg_color, 0.1);
  box-shadow: 0 1px 2px alpha(black, 0.08);
}

.settings-list > row {
  padding: 12px 16px;
}

.settings-list > row:first-child {
  border-top-left-radius: 11px;
  border-top-right-radius: 11px;
}

.settings-list > row:last-child {
  border-bottom-left-radius: 11px;
  border-bottom-right-radius: 11px;
}

.gate-window .settings-list > row:hover {
  background-color: alpha(@theme_fg_color, 0.03);
}

/* -- Pills & semantic badges --------------------------------------------- */

.gate-pill {
  font-size: 0.76em;
  font-weight: 700;
  border-radius: 99px;
  padding: 2px 9px;
  background-color: alpha(@theme_fg_color, 0.08);
  border: 1px solid alpha(@theme_fg_color, 0.1);
}

.gate-pill-teal {
  background-color: alpha(#14b8a6, 0.16);
  border-color: alpha(#14b8a6, 0.36);
  color: mix(@theme_fg_color, #2dd4bf, 0.75);
}

.gate-pill-good {
  background-color: alpha(#22c55e, 0.16);
  border-color: alpha(#22c55e, 0.36);
  color: mix(@theme_fg_color, #4ade80, 0.78);
}

.gate-pill-warn {
  background-color: alpha(#f59e0b, 0.16);
  border-color: alpha(#f59e0b, 0.4);
  color: mix(@theme_fg_color, #fbbf24, 0.8);
}

.gate-pill-blue {
  background-color: alpha(#38bdf8, 0.16);
  border-color: alpha(#38bdf8, 0.35);
  color: mix(@theme_fg_color, #7dd3fc, 0.78);
}

.gate-pill-violet {
  background-color: alpha(#a78bfa, 0.16);
  border-color: alpha(#a78bfa, 0.36);
  color: mix(@theme_fg_color, #c4b5fd, 0.78);
}

.gate-pill-danger {
  background-color: alpha(#ef4444, 0.16);
  border-color: alpha(#ef4444, 0.4);
  color: mix(@theme_fg_color, #f87171, 0.82);
}

.gate-pill-muted {
  background-color: alpha(@theme_fg_color, 0.06);
  border-color: alpha(@theme_fg_color, 0.09);
  opacity: 0.78;
}

.gate-transport {
  font-weight: 700;
  font-size: 0.74em;
  border-radius: 5px;
  padding: 2px 7px;
  background-color: alpha(@theme_fg_color, 0.08);
  border: 1px solid alpha(@theme_fg_color, 0.08);
}

.gate-good {
  color: mix(@theme_fg_color, #22c55e, 0.78);
}

.gate-warning {
  color: mix(@theme_fg_color, #f59e0b, 0.8);
}

/* -- KPI strip & device inventory ---------------------------------------- */

.gate-metric {
  padding: 14px 20px;
}

.gate-number {
  font-weight: 700;
  font-size: 1.4em;
  font-feature-settings: "tnum" 1;
}

.gate-inventory list {
  background: transparent;
  color: inherit;
}

.gate-inventory row {
  padding: 13px 16px;
  border-bottom: 1px solid alpha(@theme_fg_color, 0.08);
}

.gate-inventory row.last {
  border-bottom: none;
}

.gate-inventory .device-title {
  font-size: 1.04em;
}

.gate-inventory button.flat {
  padding: 6px;
  opacity: 0.78;
}

.gate-inventory button.flat:hover {
  opacity: 1;
  background-color: alpha(@theme_fg_color, 0.08);
}

.gate-notice {
  padding: 10px 18px;
  background-color: alpha(#14b8a6, 0.15);
  border-bottom: 1px solid alpha(#14b8a6, 0.3);
}

/* -- Notebooks / tabs (strictly theme-aware across windows & dialogs) ---- */

.gate-window notebook,
.gate-dialog notebook {
  background-color: transparent;
  border: none;
}

.gate-window notebook > header,
.gate-dialog notebook > header {
  background-color: transparent;
  border-bottom: 1px solid alpha(@theme_fg_color, 0.12);
  box-shadow: none;
}

.gate-window notebook > header tabs,
.gate-dialog notebook > header tabs {
  background-color: transparent;
}

.gate-window notebook > header tab,
.gate-dialog notebook > header tab {
  padding: 10px 14px;
  font-weight: 600;
  margin: 0;
  min-height: 20px;
  background: transparent;
  color: alpha(@theme_fg_color, 0.68);
  border: none;
  box-shadow: none;
}

.gate-window notebook > header tab:hover,
.gate-dialog notebook > header tab:hover {
  color: @theme_fg_color;
  background-color: alpha(@theme_fg_color, 0.04);
}

.gate-window notebook > header tab:checked,
.gate-dialog notebook > header tab:checked {
  box-shadow: inset 0 -2.5px #14b8a6;
  color: mix(@theme_fg_color, #2dd4bf, 0.72);
  background: transparent;
}

.gate-window notebook > stack,
.gate-dialog notebook > stack {
  background-color: @theme_bg_color;
  color: @theme_fg_color;
}

/* -- Progress bars & panels ---------------------------------------------- */

.gate-window progressbar trough {
  min-height: 6px;
  border-radius: 99px;
  border: none;
  background-color: alpha(@theme_fg_color, 0.1);
}

.gate-window progressbar progress {
  margin: 0;
  min-height: 6px;
  border-radius: 99px;
  border: none;
  background-color: #14b8a6;
}

.gate-window progressbar.gate-warning progress {
  background-color: #f59e0b;
}

.gate-window .run-panel {
  padding: 18px 20px;
}

.gate-window .run-panel-caution {
  border-color: alpha(#f59e0b, 0.42);
  background-color: mix(@theme_base_color, #f59e0b, 0.04);
}

.gate-window .flow-actions {
  border-top: 1px solid alpha(@theme_fg_color, 0.1);
  padding: 12px 0 4px;
}

.gate-window .gate-surface.run-panel {
  margin: 2px;
}

.form-card {
  padding: 16px;
}

.gate-window .diagram {
  background: #ffffff;
  border: 1px solid alpha(@theme_fg_color, 0.14);
  border-radius: 10px;
}

.gate-window .assignment {
  padding: 14px 16px;
}

/* -- Experiment Designer (.creator) & Wiring Studio ---------------------- */

.creator button.starter {
  padding: 12px;
  background-color: mix(@theme_base_color, @theme_bg_color, 0.35);
  background-image: none;
  color: @theme_fg_color;
  box-shadow: none;
  border: 1px solid alpha(@theme_fg_color, 0.12);
  border-radius: 12px;
}

.creator button.starter:hover {
  border-color: alpha(#14b8a6, 0.65);
  background-color: mix(@theme_base_color, #14b8a6, 0.06);
}

.creator button.starter.chosen {
  background-color: mix(@theme_base_color, #14b8a6, 0.12);
  border-color: #14b8a6;
  box-shadow: inset 0 0 0 1px #14b8a6;
}

.creator button.chip-preset {
  padding: 3px 10px;
  font-size: 0.8em;
  border-radius: 99px;
  background-color: alpha(@theme_fg_color, 0.06);
  background-image: none;
  border: 1px solid alpha(@theme_fg_color, 0.12);
  box-shadow: none;
}

.creator button.chip-preset:hover {
  border-color: alpha(#14b8a6, 0.55);
  background-color: alpha(#14b8a6, 0.12);
}

.wire-board-frame {
  background-color: mix(@theme_base_color, #0b141a, 0.38);
  border: 1px solid alpha(@theme_fg_color, 0.11);
  border-radius: 14px;
  padding: 14px;
}

.wire-group-header {
  font-size: 0.78em;
  font-weight: 700;
  letter-spacing: 0.4px;
  opacity: 0.72;
  padding: 6px 8px 2px;
}

.wire-group-dut {
  color: mix(@theme_fg_color, #2dd4bf, 0.72);
  opacity: 0.95;
}

button.pin {
  padding: 7px 11px;
  margin: 3px 0;
  background-color: mix(@theme_base_color, @theme_bg_color, 0.25);
  background-image: none;
  color: @theme_fg_color;
  box-shadow: none;
  border: 1px solid alpha(@theme_fg_color, 0.13);
  border-radius: 9px;
}

button.pin:hover {
  border-color: #14b8a6;
  background-color: mix(@theme_base_color, #14b8a6, 0.08);
}

button.pin.dut-pin {
  border-color: alpha(#14b8a6, 0.28);
}

button.pin.wired {
  border-color: alpha(#14b8a6, 0.45);
}

button.pin.pending {
  background-color: alpha(#f59e0b, 0.16);
  border-color: #f59e0b;
  box-shadow: inset 0 0 0 1px #f59e0b;
}

.port-dot {
  color: alpha(@theme_fg_color, 0.35);
  font-size: 1.15em;
}

.wired .port-dot {
  color: #14b8a6;
}

.pending .port-dot {
  color: #f59e0b;
}

.wire-row {
  padding: 5px 10px;
  border-radius: 9px;
  background-color: alpha(@theme_fg_color, 0.035);
  border: 1px solid alpha(@theme_fg_color, 0.08);
}

.creator .flow-actions {
  padding-top: 12px;
  border-top: 1px solid alpha(@theme_fg_color, 0.1);
}

.creator .flow-actions button {
  padding: 7px 16px;
}

.gate-issue-card {
  background-color: alpha(#f59e0b, 0.1);
  border: 1px solid alpha(#f59e0b, 0.35);
  border-radius: 12px;
  padding: 16px;
}

.gate-error-banner {
  background-color: alpha(#ef4444, 0.14);
  border: 1px solid alpha(#ef4444, 0.38);
  border-radius: 9px;
  padding: 8px 12px;
  color: mix(@theme_fg_color, #f87171, 0.8);
}

/* -- Test Builder (theme-aware split workbench) -------------------------- */

.test-builder {
  background-color: @theme_bg_color;
  color: @theme_fg_color;
}

.test-builder .builder-nav {
  background-color: mix(@theme_bg_color, #0b141a, 0.38);
  padding: 10px 8px;
  border-right: 1px solid alpha(@theme_fg_color, 0.1);
}

.test-builder .builder-nav row {
  padding: 9px 11px;
  margin-bottom: 2px;
  border-radius: 8px;
  color: @theme_fg_color;
}

.test-builder .builder-nav row:hover {
  background-color: alpha(@theme_fg_color, 0.07);
}

.test-builder .builder-nav row:selected {
  background-color: alpha(#14b8a6, 0.2);
  box-shadow: inset 3px 0 0 #14b8a6;
  color: mix(@theme_fg_color, #5eead4, 0.65);
}

.test-builder .builder-page {
  padding: 20px 24px;
  background-color: @theme_bg_color;
  color: @theme_fg_color;
}

.test-builder .builder-card {
  background-color: mix(@theme_base_color, @theme_bg_color, 0.35);
  color: @theme_fg_color;
  border: 1px solid alpha(@theme_fg_color, 0.11);
  border-radius: 11px;
  padding: 12px 14px;
}

.test-builder .builder-footer {
  padding: 10px 16px;
  border-top: 1px solid alpha(@theme_fg_color, 0.1);
  background-color: mix(@theme_bg_color, #0b141a, 0.25);
}

.test-builder .builder-count {
  font-size: 0.76em;
  font-weight: 700;
  border-radius: 99px;
  padding: 1px 7px;
  background-color: alpha(@theme_fg_color, 0.09);
  color: alpha(@theme_fg_color, 0.75);
}

.test-builder .builder-nav row:selected .builder-count {
  background-color: alpha(#14b8a6, 0.28);
  color: mix(@theme_fg_color, #5eead4, 0.8);
}

.test-builder .builder-json-bar {
  padding: 12px 16px 6px;
}

.test-builder .builder-json-frame {
  margin: 0 16px 12px;
  border-radius: 10px;
  border: 1px solid alpha(@theme_fg_color, 0.14);
}

/* -- Dynamic expression controls (fx picker & inline preview) ------------ */

.test-builder menubutton.fx-button > button {
  min-width: 40px;
  min-height: 0;
  padding: 4px 10px;
  font-family: monospace;
  font-weight: 700;
  font-style: italic;
  font-size: 0.88em;
  border-radius: 7px;
  background-color: alpha(@theme_fg_color, 0.06);
  background-image: none;
  border: 1px solid alpha(@theme_fg_color, 0.14);
  color: alpha(@theme_fg_color, 0.78);
  box-shadow: none;
}

.test-builder menubutton.fx-button > button:hover {
  background-color: alpha(#14b8a6, 0.14);
  border-color: alpha(#14b8a6, 0.5);
  color: mix(@theme_fg_color, #2dd4bf, 0.8);
}

.test-builder menubutton.fx-button.fx-button-active > button {
  background-color: alpha(#14b8a6, 0.18);
  border-color: alpha(#14b8a6, 0.52);
  color: mix(@theme_fg_color, #2dd4bf, 0.85);
}

.fx-popover > contents {
  padding: 12px;
  border-radius: 12px;
  background-color: @theme_bg_color;
  color: @theme_fg_color;
  border: 1px solid alpha(@theme_fg_color, 0.14);
}

.fx-section-title {
  font-size: 0.76em;
  font-weight: 700;
  letter-spacing: 0.6px;
  text-transform: uppercase;
  opacity: 0.62;
  margin-top: 6px;
}

.fx-popover button.fx-item {
  padding: 7px 10px;
  border-radius: 8px;
  background-color: alpha(@theme_fg_color, 0.04);
  background-image: none;
  border: 1px solid alpha(@theme_fg_color, 0.09);
  color: @theme_fg_color;
  box-shadow: none;
}

.fx-popover button.fx-item:hover {
  background-color: alpha(#14b8a6, 0.13);
  border-color: alpha(#14b8a6, 0.45);
}

.fx-popover button.fx-cap-btn {
  padding: 5px 9px;
  border-radius: 8px;
  font-family: monospace;
  font-size: 0.8em;
  font-weight: 600;
  background-color: alpha(#38bdf8, 0.11);
  background-image: none;
  border: 1px solid alpha(#38bdf8, 0.3);
  color: mix(@theme_fg_color, #7dd3fc, 0.82);
  box-shadow: none;
}

.fx-popover button.fx-cap-btn:hover {
  background-color: alpha(#38bdf8, 0.22);
  border-color: alpha(#38bdf8, 0.55);
}

.fx-popover button.fx-create-btn {
  padding: 4px 10px;
  border-radius: 7px;
  font-size: 0.84em;
  font-weight: 600;
  background-color: alpha(#14b8a6, 0.14);
  background-image: none;
  border: 1px solid alpha(#14b8a6, 0.45);
  color: mix(@theme_fg_color, #2dd4bf, 0.85);
  box-shadow: none;
}

.fx-popover button.fx-create-btn:hover {
  background-color: alpha(#14b8a6, 0.24);
  border-color: #14b8a6;
}

.fx-popover button.fx-tab {
  padding: 3px 9px;
  border-radius: 99px;
  font-size: 0.8em;
  font-weight: 600;
  background-color: alpha(@theme_fg_color, 0.06);
  background-image: none;
  border: 1px solid alpha(@theme_fg_color, 0.1);
  color: alpha(@theme_fg_color, 0.78);
  box-shadow: none;
}

.fx-popover button.fx-tab:hover {
  background-color: alpha(@theme_fg_color, 0.12);
}

.fx-popover button.fx-tab.fx-tab-active {
  background-color: alpha(#14b8a6, 0.2);
  border-color: alpha(#14b8a6, 0.52);
  color: mix(@theme_fg_color, #5eead4, 0.85);
}

.fx-code {
  font-family: monospace;
  font-size: 0.84em;
  padding: 1px 6px;
  border-radius: 5px;
  background-color: alpha(@theme_fg_color, 0.08);
  color: mix(@theme_fg_color, #5eead4, 0.65);
}

.fx-preview {
  font-size: 0.82em;
  font-family: monospace;
  padding: 1px 2px;
}

.fx-preview-ok {
  color: mix(@theme_fg_color, #22c55e, 0.78);
}

.fx-preview-dynamic {
  color: mix(@theme_fg_color, #38bdf8, 0.82);
}

.fx-preview-error {
  color: mix(@theme_fg_color, #f87171, 0.86);
}

/* -- Results table & summary grid ---------------------------------------- */

.gate-table-header {
  font-weight: 700;
  font-size: 0.86em;
  opacity: 0.78;
}

.gate-table-cell {
  font-family: monospace;
  font-feature-settings: "tnum" 1;
  font-size: 0.92em;
}
'''

# Adaptive translucent instrument tiles that read crisply on both dark and light themes.
ART = {
    'brand': ('rgba(20,184,166,0.22)', 'rgba(45,212,191,0.55)', '#2dd4bf',
              'M5 20h7l4-11 6 22 5-16 3 5h5'),
    'oscilloscope': ('rgba(167,139,250,0.16)', 'rgba(167,139,250,0.42)', '#c4b5fd',
                     'M5 9h30v22H5z M9 13h17v14H9z M10 21h3l3-5 4 8 3-4h2 M30 15h1m-1 5h1m-1 5h1'),
    'multimeter': ('rgba(56,189,248,0.16)', 'rgba(56,189,248,0.42)', '#7dd3fc',
                   'M10 5h20v30H10z M14 9h12v7H14z M24 24a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M20 24l3-3 M15 31h1m8 0h1'),
    'power_supply': ('rgba(245,158,11,0.16)', 'rgba(245,158,11,0.42)', '#fcd34d',
                     'M4 9h32v22H4z M8 13h14v9H8z M9 26h2m4 0h2 M28 14v6m-3-3h6 M26 26h4'),
    'calibrator': ('rgba(52,211,153,0.16)', 'rgba(52,211,153,0.42)', '#6ee7b7',
                   'M6 9h28v22H6z M10 14h20v7H10z M11 26h6m6 0h6'),
    'other': ('rgba(20,184,166,0.15)', 'rgba(20,184,166,0.38)', '#5eead4',
              'M6 10h28v20H6z M10 20h4l3-5 5 10 3-5h5'),
}

CATEGORY_PILLS = {
    'multimeter': ('DMM', 'gate-pill-blue'),
    'power_supply': ('PSU', 'gate-pill-warn'),
    'oscilloscope': ('OSC', 'gate-pill-violet'),
    'calibrator': ('CAL', 'gate-pill-good'),
    'smu': ('SMU', 'gate-pill-teal'),
    'thermometer': ('TEMP', 'gate-pill-teal'),
}


@lru_cache(maxsize=12)
def illustration(kind):
    fill, border, ink, path = ART.get(kind, ART['other'])
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 40 40">
    <rect x="1" y="1" width="38" height="38" rx="9" fill="{fill}" stroke="{border}" stroke-width="1.2"/>
    <path fill="none" stroke="{ink}" stroke-width="{2.5 if kind == 'brand' else 1.7}"
          stroke-linecap="round" stroke-linejoin="round" d="{path}"/></svg>'''
    try:
        loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
        loader.write(svg.encode())
        loader.close()
        return Gdk.Texture.new_for_pixbuf(loader.get_pixbuf())
    except GLib.Error:
        return Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).lookup_icon(
            'computer-symbolic', None, 44, 1, Gtk.TextDirection.NONE, Gtk.IconLookupFlags(0))


def pill(text, tone='muted'):
    classes = ['gate-pill']
    if tone:
        classes.append('gate-pill-' + tone)
    return Gtk.Label(label=text, css_classes=classes, halign=Gtk.Align.START, valign=Gtk.Align.CENTER)


def category_pill(category):
    text, style = CATEGORY_PILLS.get(category, ('INST', 'gate-pill-muted'))
    return Gtk.Label(label=text, css_classes=['gate-pill', style], valign=Gtk.Align.CENTER)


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
    fields = name.split(',')
    if len(fields) >= 4 and fields[0] and fields[1]:
        return ' '.join(field.strip() for field in fields[:2])
    return name


def step_buttons(tabs, labels):
    bar = Gtk.Box(spacing=10, css_classes=['flow-actions'])
    back = Gtk.Button(label='←  Back')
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
