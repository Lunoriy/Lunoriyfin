"""Reading: one chapter at a time, on the same glass as everything else."""
import mimetypes
import time
from posixpath import normpath
from urllib.parse import unquote, urlparse

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from .library import Epub  # noqa: E402
from .parts import CENTER, FAR, H, V, box, button, long_menu, menu_box, text  # noqa: E402

LOOK = """html{background:transparent!important} body{background:transparent!important;color:rgba(255,255,255,.93)!important;font:%dpx/1.72 'Adwaita Sans',Inter,sans-serif!important;max-width:44em;margin:0 auto!important;
padding:26px 34px 130px!important;text-shadow:0 1px 8px rgba(0,8,30,.3)} body *{background:transparent!important;color:inherit!important;font-family:inherit!important;line-height:inherit!important}
p{margin:0 0 .85em!important;text-indent:0!important} img,svg,image{max-width:100%%!important;max-height:92vh!important;height:auto;border-radius:14px;display:block;margin:12px auto} a{color:#99cbff!important}
::selection{background:rgba(255,255,255,.3)} ::-webkit-scrollbar{width:13px} ::-webkit-scrollbar-thumb{background:rgba(255,255,255,.38);background-clip:padding-box;border:4px solid transparent;border-radius:13px;min-height:60px} ::-webkit-scrollbar-thumb:hover{background-color:rgba(255,255,255,.62)}"""
PLACE = "(()=>{const d=document.scrollingElement;return d.scrollTop/Math.max(1,d.scrollHeight-innerHeight)})()"


class Reader(Gtk.Box):
    def __init__(self, app, row):
        super().__init__(orientation=V)
        self.app, self.lib, self.row, self.book = app, app.lib, row, Epub(row["path"])
        self.chapter, self.want, self.size, self.closed = min(row["chapter"], len(self.book.chapters) - 1), row["place"], self.lib.settings.get("font", 19), False
        context = WebKit.WebContext()
        context.register_uri_scheme("book", self.serve)
        self.view = WebKit.WebView(web_context=context, network_session=WebKit.NetworkSession.new_ephemeral(), vexpand=True)
        s = self.view.get_settings()
        s.set_enable_javascript_markup(False)   # nothing inside a book may run
        s.set_hardware_acceleration_policy(WebKit.HardwareAccelerationPolicy.NEVER)
        clear_colour = Gdk.RGBA()
        clear_colour.parse("rgba(0,0,0,0)")
        self.view.set_background_color(clear_colour)
        self.view.connect("load-changed", self.loaded)
        self.view.connect("decide-policy", self.decide)
        self.where = text("", "dim", "small", "num")
        self.contents = button("", "round", self.menu, "fin-list-symbolic", "Chapters")
        head = Gtk.CenterBox(css_classes=["headbar"], start_widget=box(H, button("", "round", app.leave_reader, "fin-left-symbolic", "Back to the library"),
                                                                   box(V, text(row["title"], "name", max_width_chars=48), self.where, valign=CENTER), gap=8),
                             end_widget=box(H, button("A−", "round", lambda: self.font(-1), tip="Smaller"), button("A+", "round", lambda: self.font(1), tip="Larger"), self.contents,
                                            button("", "round", lambda: self.turn(-1), "fin-up-symbolic", "Previous chapter"), button("", "round", lambda: self.turn(1), "fin-down-symbolic", "Next chapter"),
                                            Gtk.WindowControls(side=Gtk.PackType.END, valign=CENTER), gap=4))
        self.append(Gtk.WindowHandle(child=head))
        self.append(self.view)
        self.since = time.monotonic()
        self.style()
        self.open()
        self.timer = GLib.timeout_add_seconds(4, self.note)

    def serve(self, request):
        name = normpath(unquote(urlparse(request.get_uri()).path).lstrip("/"))
        try:
            data = self.book.zip.read(name)
        except KeyError:
            request.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "missing", Gio.IOErrorEnum.NOT_FOUND))
            return
        kind = "application/xhtml+xml" if name.endswith((".xhtml", ".html", ".htm")) else mimetypes.guess_type(name)[0] or "application/octet-stream"
        request.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data)), len(data), kind)

    def decide(self, _v, decision, kind):
        """Stay inside the book."""
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            if not uri.startswith("book:"):
                decision.ignore()
                return True
            name = normpath(unquote(urlparse(uri).path).lstrip("/"))
            if name in self.book.chapters:
                self.chapter = self.book.chapters.index(name)
        return False

    def style(self):
        m = self.view.get_user_content_manager()
        m.remove_all_style_sheets()
        m.add_style_sheet(WebKit.UserStyleSheet.new(LOOK % self.size, WebKit.UserContentInjectedFrames.ALL_FRAMES, WebKit.UserStyleLevel.USER, None, None))

    def open(self):
        from urllib.parse import quote
        self.view.load_uri("book:///" + quote(self.book.chapters[self.chapter]))

    def loaded(self, _v, event):
        if event == WebKit.LoadEvent.FINISHED:
            if self.want:
                self.view.evaluate_javascript(f"setTimeout(()=>{{const d=document.scrollingElement;d.scrollTop={self.want}*(d.scrollHeight-innerHeight)}},60)", -1, None, None, None, None)
            self.want = 0
            self.view.grab_focus()
            self.show_place(0)

    def part(self, place):
        sizes = self.book.sizes
        return (sum(sizes[:self.chapter]) + sizes[self.chapter] * place) / max(1, sum(sizes))

    def show_place(self, place):
        self.where.set_label(f"{self.part(place) * 100:.0f} % · Section {self.chapter + 1} of {len(self.book.chapters)}")

    def note(self):
        def got(v, r):
            try:
                self.keep(v.evaluate_javascript_finish(r).to_double())
            except GLib.Error:
                pass
        if not self.closed and not self.view.is_loading():
            self.view.evaluate_javascript(PLACE, -1, None, None, None, got)
        return not self.closed

    def keep(self, place):
        place = min(1, max(0, place))
        self.lib.read_to(self.row["id"], self.chapter, place, self.part(place))
        self.show_place(place)
        if self.app.window.is_active():
            self.lib.log("book", min(5, time.monotonic() - self.since))
        self.since = time.monotonic()

    def turn(self, by):
        to = self.chapter + by
        if 0 <= to < len(self.book.chapters):
            self.chapter, self.want = to, 0
            self.keep(0)
            self.open()

    def font(self, by):
        self.size = max(13, min(34, self.size + by))
        self.lib.save("font", self.size)
        self.style()

    def menu(self):
        pop = self.app.layer

        def go(i):
            self.chapter, self.want = i, 0
            self.open()
        items = menu_box([(f"Section {i + 1}", lambda i=i: go(i), i == self.chapter) for i in range(len(self.book.chapters))], pop)
        pop.open(self.contents, long_menu(items, 460, 230))

    def key_pressed(self, key, _state):
        name = Gdk.keyval_name(key)
        if name == "Escape":
            self.app.leave_reader()
        elif name in ("Left", "Right"):
            self.turn(1 if name == "Right" else -1)
        else:
            return False
        return True

    def close(self):
        self.closed = True
        GLib.source_remove(self.timer)
        self.view.try_close()
