"""calm-preview's half inside Nemo: while a preview is open, tell it where the selection goes.

Does nothing at all until calm-preview says it has opened over one of Nemo's windows, and lets go when it closes.
Spec: docs/specs/005-calm-preview.md
"""
from gi.repository import Gdk, GdkX11, Gio, GLib, GObject, Gtk, Nemo  # noqa: F401

NAME, PATH = "org.nemo.Preview", "/org/nemo/Preview"
VIEWS = ("NemoListView", "NemoIconView", "NemoCompactView")
ICONS = ("NemoIconContainer", "NemoIconViewContainer")


def kind(widget):
    return GObject.type_name(widget.__gtype__)


def inside(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        children = []
        widget.forall(children.append)
        for child in children:
            yield from inside(child)


class CalmPreview(GObject.GObject, Nemo.MenuProvider):
    def __init__(self):
        super().__init__()
        self.held = []  # (widget, handler) pairs, only while a preview is open
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.bus.signal_subscribe(NAME, "org.calm.Preview", "Open", PATH, None, Gio.DBusSignalFlags.NONE, self.opened)

    def get_file_items(self, _window, _files):
        return []

    def call(self, face, method, args=None):
        self.bus.call(NAME, PATH, face, method, args, None, Gio.DBusCallFlags.NO_AUTO_START, -1, None, None)

    def close(self, *_):
        self.call(NAME, "Close")

    def opened(self, _bus, _sender, _path, _face, _signal, args):
        for widget, handler in self.held:
            if widget.handler_is_connected(handler):
                widget.disconnect(handler)
        self.held = []
        xid = args.unpack()[0]
        for window in Gtk.Window.list_toplevels():
            if xid and window.get_window() and window.get_window().get_xid() == xid:
                self.hold(window, "key-press-event", self.key)
                self.hold(window, "destroy", self.gone)
                for widget in inside(window):
                    if kind(widget) in VIEWS:
                        self.follow(widget)

    def hold(self, widget, signal, answer):
        self.held.append((widget, widget.connect(signal, answer)))

    def follow(self, view):
        self.hold(view, "begin_loading", self.close)
        for widget in inside(view):
            if isinstance(widget, Gtk.TreeView):
                self.hold(widget.get_selection(), "changed", self.from_list)
                self.from_list(widget.get_selection())  # it may have moved while the preview was opening
                return
            if kind(widget) in ICONS:
                self.hold(widget, "selection_changed", self.from_icons)
                self.from_icons(widget)
                return

    def from_list(self, selection):
        model, paths = selection.get_selected_rows()
        if paths:
            file = model.get_value(model.get_iter(paths[0]), 0)
            if file:  # the "loading" row under an opened folder has none
                self.select(file.get_uri())

    def from_icons(self, icons):
        reach = icons.get_accessible()
        if reach.get_selection_count():
            self.select(reach.ref_selection(0).get_name())

    def select(self, where):
        self.call("org.calm.Preview", "Select", GLib.Variant("(s)", (where,)))

    def key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.close()  # and let Nemo open the file
        return False

    def gone(self, *_):
        self.held = []
        self.close()
        self.bus.flush_sync(None)
