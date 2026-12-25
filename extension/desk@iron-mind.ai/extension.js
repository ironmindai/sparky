// Desk Bridge: the compositor-side half of the `desk` agent toolkit.
// Exposes what Wayland clients cannot see for themselves (global window
// geometry, stacking order, focus) plus basic window management, on the
// shell's own session-bus connection:
//   dest org.gnome.Shell, path /ai/ironmind/Desk, interface ai.ironmind.Desk
// Every method returns one JSON string: {"ok": true, ...} or {"ok": false, "error": "..."}.

import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {getInputSourceManager} from 'resource:///org/gnome/shell/ui/status/keyboard.js';

const API_VERSION = 1;
const OBJECT_PATH = '/ai/ironmind/Desk';
const IFACE = `
<node>
  <interface name="ai.ironmind.Desk">
    <method name="Info"><arg type="s" direction="out" name="json"/></method>
    <method name="Windows"><arg type="s" direction="out" name="json"/></method>
    <method name="Pointer"><arg type="s" direction="out" name="json"/></method>
    <method name="Activate">
      <arg type="s" direction="in" name="id"/>
      <arg type="s" direction="out" name="json"/>
    </method>
    <method name="Close">
      <arg type="s" direction="in" name="id"/>
      <arg type="s" direction="out" name="json"/>
    </method>
    <method name="SetState">
      <arg type="s" direction="in" name="id"/>
      <arg type="s" direction="in" name="state"/>
      <arg type="s" direction="out" name="json"/>
    </method>
    <method name="MoveResize">
      <arg type="s" direction="in" name="id"/>
      <arg type="i" direction="in" name="x"/>
      <arg type="i" direction="in" name="y"/>
      <arg type="i" direction="in" name="width"/>
      <arg type="i" direction="in" name="height"/>
      <arg type="s" direction="out" name="json"/>
    </method>
    <method name="InputSource">
      <arg type="s" direction="in" name="id"/>
      <arg type="s" direction="out" name="json"/>
    </method>
  </interface>
</node>`;

const rect = r => ({x: r.x, y: r.y, w: r.width, h: r.height});

function windowTypeName(type) {
    for (const [name, value] of Object.entries(Meta.WindowType)) {
        if (value === type)
            return name.toLowerCase();
    }
    return `${type}`;
}

function describe(win) {
    const ws = win.get_workspace();
    return {
        id: `${win.get_id()}`,
        title: win.get_title() ?? '',
        wm_class: win.get_wm_class() ?? '',
        app_id: win.get_sandboxed_app_id() ?? win.get_gtk_application_id() ?? '',
        pid: win.get_pid(),
        client: win.get_client_type() === Meta.WindowClientType.X11 ? 'x11' : 'wayland',
        type: windowTypeName(win.get_window_type()),
        frame: rect(win.get_frame_rect()),
        buffer: rect(win.get_buffer_rect()),
        monitor: win.get_monitor(),
        workspace: ws ? ws.index() : -1,
        all_workspaces: win.is_on_all_workspaces(),
        focus: win.has_focus(),
        minimized: win.minimized,
        maximized: win.is_maximized(),
        fullscreen: win.is_fullscreen(),
        above: win.is_above(),
        skip_taskbar: win.is_skip_taskbar(),
        visible: win.showing_on_its_workspace() &&
            (win.is_on_all_workspaces() ||
             ws === global.workspace_manager.get_active_workspace()),
    };
}

// Top-most first.
function stackedWindows() {
    return global.get_window_actors()
        .map(actor => actor.meta_window)
        .filter(win => win && !win.is_override_redirect())
        .reverse();
}

function findWindow(id) {
    const win = global.get_window_actors()
        .map(actor => actor.meta_window)
        .find(w => w && `${w.get_id()}` === id);
    if (!win)
        throw new Error(`no window with id ${id}`);
    return win;
}

function reply(fn) {
    try {
        return JSON.stringify({ok: true, ...(fn() ?? {})});
    } catch (e) {
        return JSON.stringify({ok: false, error: `${e.message ?? e}`});
    }
}

class DeskService {
    Info() {
        return reply(() => {
            const display = global.display;
            const wm = global.workspace_manager;
            const monitors = [];
            for (let i = 0; i < display.get_n_monitors(); i++) {
                monitors.push({
                    index: i,
                    ...rect(display.get_monitor_geometry(i)),
                    scale: display.get_monitor_scale(i),
                    primary: i === display.get_primary_monitor(),
                });
            }
            const mgr = getInputSourceManager();
            const focus = display.get_focus_window();
            return {
                api: API_VERSION,
                monitors,
                workspace: wm.get_active_workspace_index(),
                workspaces: wm.get_n_workspaces(),
                overview: Main.overview.visible,
                focus: focus ? `${focus.get_id()}` : '',
                input_source: mgr.currentSource?.id ?? '',
                input_sources: Object.values(mgr.inputSources).map(s => s.id),
                modal: Main.modalCount > 0,
                locked: Main.sessionMode.isLocked,
            };
        });
    }

    Windows() {
        return reply(() => ({windows: stackedWindows().map(describe)}));
    }

    Pointer() {
        return reply(() => {
            const [x, y, mods] = global.get_pointer();
            return {x, y, mods};
        });
    }

    Activate(id) {
        return reply(() => {
            const win = findWindow(id);
            Main.activateWindow(win);
            return {window: describe(win)};
        });
    }

    Close(id) {
        return reply(() => {
            findWindow(id).delete(global.get_current_time());
        });
    }

    SetState(id, state) {
        return reply(() => {
            const win = findWindow(id);
            const actions = {
                maximize: () => win.maximize(Meta.MaximizeFlags.BOTH),
                unmaximize: () => win.unmaximize(Meta.MaximizeFlags.BOTH),
                minimize: () => win.minimize(),
                unminimize: () => win.unminimize(),
                fullscreen: () => win.make_fullscreen(),
                unfullscreen: () => win.unmake_fullscreen(),
                above: () => win.make_above(),
                unabove: () => win.unmake_above(),
                raise: () => win.raise(),
            };
            if (!(state in actions))
                throw new Error(`unknown state ${state}; one of ${Object.keys(actions).join(', ')}`);
            actions[state]();
            return {window: describe(win)};
        });
    }

    MoveResize(id, x, y, width, height) {
        return reply(() => {
            const win = findWindow(id);
            if (win.is_fullscreen())
                win.unmake_fullscreen();
            if (win.is_maximized())
                win.unmaximize(Meta.MaximizeFlags.BOTH);
            if (width > 0 && height > 0)
                win.move_resize_frame(true, x, y, width, height);
            else
                win.move_frame(true, x, y);
            return {window: describe(win)};
        });
    }

    InputSource(id) {
        return reply(() => {
            const mgr = getInputSourceManager();
            const source = Object.values(mgr.inputSources).find(s => s.id === id);
            if (!source)
                throw new Error(`no input source ${id}`);
            source.activate();
            return {input_source: id};
        });
    }
}

export default class DeskExtension extends Extension {
    enable() {
        this._service = new DeskService();
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this._service);
        this._dbus.export(Gio.DBus.session, OBJECT_PATH);
    }

    disable() {
        this._dbus?.unexport();
        this._dbus = null;
        this._service = null;
    }
}
