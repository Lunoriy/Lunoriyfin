"""Lunoriyfin: the window and its pages."""
import ctypes
import random
import sys
import time
from pathlib import Path

import gi

for _n, _v in (("Gtk", "4.0"), ("Adw", "1"), ("Gdk", "4.0"), ("Gsk", "4.0")):
    gi.require_version(_n, _v)
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import accounts, people  # noqa: E402
from .dashboard import dashboard  # noqa: E402
from .library import Library  # noqa: E402
from .mpris import Mpris  # noqa: E402
from .motion import Deck, Layer, Segmented, Stage, calm  # noqa: E402
from .music import Music  # noqa: E402
from .parts import (CENTER, FAR, FILL, START, TOP, Art, Flow, H, Item, Shelf, V, box, button, card, clear, clock, glide, length, long_menu, mark, menu_box, place, right_click,  # noqa: E402
                    text, title)

ID = "io.github.lunoriy.Lunoriyfin"
PAGES = (("home", "Home"), ("shows", "Anime"), ("music", "Music"), ("books", "Books"), ("dashboard", "Dashboard"))
NAMES = [p[0] for p in PAGES]
SORTS = (("name", "Name"), ("new", "Recently added"), ("score", "Rating"), ("year", "Year"))


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=ID)
        self.window = self.player = self.reader = self.me = self.last = None
        self.page, self.trail, self.genre, self.version, self.scanned, self.cookie, self.waiting = "home", [], None, None, 0, 0, 0
        self.rows, self.now, self.arts, self.places, self.kept, self.stamp = {}, None, {}, {}, {}, 0

    def do_activate(self):
        if self.window:
            return self.window.present()
        self.lib = Library(lambda: GLib.idle_add(self.fresh), lambda s: GLib.idle_add(self.say, s))
        self.mpris, self.music = Mpris(self), Music(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        css = Gtk.CssProvider()
        css.load_from_path(str(Path(__file__).with_name("style.css")))
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(str(Path(__file__).with_name("icons")))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        self.build()
        me = people.known(self.lib)
        self.enter(me) if me else self.root.show(people.Gate(self))
        self.window.present()
        self.scan()

    # ---- who is here
    def enter(self, u, stay=None):
        if stay:
            people.remember(self.lib, u["id"])
        self.lib.run("update user set seen=? where id=?", time.time(), u["id"])
        self.me = u
        if self.last:
            self.last.dismiss()
        self.lib.act(u["id"], u["role"])
        self.lib.settings = self.lib.wishes()
        tabs = Segmented([p for p in PAGES if p[0] != "dashboard" or u["role"] == "admin"], self.go, "home")
        self.head.insert_child_after(tabs, self.tabs)
        self.head.remove(self.tabs)
        self.tabs = tabs
        self.face()
        for _s, w, *_ in self.kept.values():
            self.stack.drop(w)
        self.kept, self.places, self.trail, self.genre, self.page, self.folder = {}, {}, [], None, None, None
        self.stamp += 1
        self.go("home")
        self.music.back()
        if self.root.page is not self.library:
            self.root.show(self.library, "push")

    def face(self):
        self.options.set_child(people.Portrait(self.me, 32, still=True, halign=CENTER))

    def me_again(self):
        """Name, role or picture have changed."""
        was, self.me = self.me, accounts.user(self.lib, self.me["id"])
        self.lib.act(self.me["id"], self.me["role"])
        self.face()
        self.redraw()

    def sign_out(self):
        self.music.leave()
        people.forget(self.lib)
        self.me = None
        self.lib.act(None)
        self.root.show(people.Gate(self), "pop")

    # ---- window
    def build(self):
        self.tabs = Segmented(PAGES, self.go, "home")
        self.find = Gtk.Entry(css_classes=["find"], placeholder_text="Search", primary_icon_name="fin-find-symbolic", width_request=190, valign=CENTER)
        self.find.connect("changed", lambda e: self.search())
        self.options = button("", "round", self.settings_menu, "fin-gear-symbolic", "Your account")
        self.back = button("", "round", self.go_back, "fin-left-symbolic", "Back", visible=False)
        self.note = text("", "dim", "small", "num", visible=False)
        self.head = box(H, self.back, self.tabs, gap=4)
        self.top = Gtk.CenterBox(css_classes=["headbar"], start_widget=self.head,
                                 end_widget=box(H, self.note, self.find, self.options, Gtk.WindowControls(side=Gtk.PackType.END, valign=CENTER), gap=8))
        self.stack = Stage()
        over = Deck(self.stack, lambda: [(over.bounds(w), 0 if w is self.top else 34) for w in ((self.top, self.music.row) if self.scrolled() else (self.music.row,))])
        over.add_overlay(Gtk.WindowHandle(child=self.top, valign=START, height_request=TOP))
        over.add_overlay(self.music.island)
        self.root, self.library = Stage(), over
        over.keep = True
        self.layer = Layer()
        self.layer.stage = self.stack
        whole = Deck(self.root, lambda: [(self.layer.pane(), 22)])
        whole.add_overlay(self.layer)
        self.toasts = Adw.ToastOverlay(child=whole)
        w, h = self.lib.common.get("size", [1280, 820])
        self.window = Adw.ApplicationWindow(application=self, title="Lunoriyfin", default_width=w, default_height=h, content=self.toasts, width_request=760, height_request=520)
        self.window.add_css_class("fin")
        self.window.layer = self.layer
        self.window.connect("close-request", self.closing)
        self.window.connect("notify::is-active", lambda w, _p: w.is_active() and time.time() - self.scanned > 30 and self.scan())
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.window.add_controller(keys)
        mouse = Gtk.GestureClick(button=8)
        mouse.connect("pressed", lambda *_: None if self.player or self.reader or not self.me else self.go_back())
        self.window.add_controller(mouse)

    def scrolled(self):
        """The bar only needs glass when something runs below it."""
        s = self.scroller(self.stack.page)
        on = bool(s) and isinstance(s, Flow) and s.get_vadjustment().get_value() > 2
        return on

    def scan(self):
        self.scanned = time.time()
        self.lib.scan()

    def say(self, words):
        self.note.set_label(words)
        self.note.set_visible(bool(words))
        return False

    def toast(self, words):
        if self.last:   # never a queue of old news
            self.last.dismiss()
        self.last = Adw.Toast(title=GLib.markup_escape_text(words), timeout=3)
        self.toasts.add_toast(self.last)

    def fresh(self):
        """The worker found something: draw the page again, but only if the data really changed and at most every two seconds."""
        if not self.waiting:
            self.waiting = GLib.timeout_add(400 if self.version is None else 2000, self.redraw_if_new)
        return False

    def redraw_if_new(self):
        self.waiting = 0
        version = self.lib.one("pragma data_version")[0]
        if version != self.version:
            self.version = version
            if not self.me:
                return False
            if self.player or self.reader or self.stack.pending or self.stack.anim or self.layer.is_open or self.page == "profile":
                self.stamp += 1
            else:
                self.redraw()
        return False

    def closing(self, _w):
        self.lib.stop = True
        if not self.window.is_maximized() and not self.window.is_fullscreen():
            self.lib.save("size", [self.window.get_width(), self.window.get_height()])
        if self.player:
            self.player.close()
        if self.reader:
            self.reader.close()
        if self.music.track:
            self.music.leave()
        return False

    def key(self, _c, key, _code, state):
        ctrl, name = state & Gdk.ModifierType.CONTROL_MASK, Gdk.keyval_name(key)
        if ctrl and name == "q":
            self.window.close()
            return True
        if ctrl and name != "f" or not self.me:
            return False
        if self.layer.is_open:
            if name == "Escape":
                self.layer.popdown()
            return name == "Escape"
        for view in (self.player, self.reader):
            if view:
                return view.key_pressed(key, state)
        writing = isinstance(self.window.get_focus(), Gtk.Text)
        if ctrl or name == "slash" and not writing:
            self.find.grab_focus()
        elif name == "Escape":
            self.go_back()
        elif name == "F11":
            self.fullscreen()
        elif name == "space" and self.music.track and not writing:
            self.music.toggle()
        else:
            return False
        return True

    # ---- moving around
    def go(self, page, keep=False):
        if page == self.page and self.stack.page and not keep:
            return
        before = self.page
        self.remember()
        if not keep:
            self.trail = [] if page in NAMES else [*self.trail, self.page]
        self.page = page
        if page != "search" and self.find.get_text():
            self.find.set_text("")
        if keep:
            kind = "pop"
        elif page in NAMES and before in NAMES:
            kind = "right" if NAMES.index(page) > NAMES.index(before) else "left"
        else:
            kind = "push"
        self.show_page(kind, self.places.get(page, 0) if keep else 0)

    def remember(self):
        s = self.scroller(self.stack.page)
        self.places[self.page] = s.get_vadjustment().get_value() if s else 0

    def go_back(self):
        if self.trail:
            start = self.spot(self.poster) if isinstance(self.page, tuple) and self.page[0] == "show" and getattr(self, "poster", None) else None
            texture, id = (self.poster.texture, self.page[1]) if start else (None, None)
            self.go(self.trail.pop(), True)
            self.poster = None
            if texture and id in self.arts:
                self.layer.fly(texture, start, self.arts[id], 18, lambda: None)
        elif self.page == "search":
            self.go("home")

    def spot(self, w):
        ok, r = w.compute_bounds(self.layer)
        return (r.origin.x, r.origin.y, r.size.width, r.size.height) if ok and r.size.width > 1 else None

    def open_show(self, id, art=None):
        """The cover that was pressed flies to its place on the page of the series."""
        start, texture = (self.spot(art), art.texture) if art else (None, None)
        self.go(("show", id))
        if start and texture and self.poster:
            self.poster.texture, self.poster.shown = texture, 1   # the same picture, no need to load it again
            self.layer.fly(texture, start, self.poster, 18, lambda: None)

    def make(self):
        self.arts = {}
        if isinstance(self.page, tuple):
            return self.show_view(self.page[1]) if self.page[0] == "show" else self.playlist(self.page[1])
        return {"home": self.home, "shows": self.shows, "music": self.songs, "books": self.books, "search": self.found, "dashboard": lambda: people.admin(self), "profile": lambda: people.profile(self)}[self.page]()

    def show_page(self, kind="none", at=0):
        old = self.kept.get(self.page)
        if old and old[0] == self.stamp:   # nothing changed since: the page is still there, with its place
            _s, new, self.arts, self.rows = old
            at = 0
        else:
            self.rows = {}
            new = self.make()
            if self.page in NAMES:
                new.keep = True
                self.kept[self.page] = (self.stamp, new, self.arts, self.rows)
                if old:
                    self.stack.drop(old[1])
        if at:
            s = self.scroller(new)
            a = s.get_vadjustment() if s else None

            def settle(a, *_):
                if a.get_upper() - a.get_page_size() >= at - 1:
                    a.disconnect(wait)
                    a.set_value(at)
            if a:
                wait = a.connect("changed", settle)
        tab = self.page if self.page in NAMES else {"show": "shows", "list": "music"}[self.page[0]] if isinstance(self.page, tuple) else None
        self.stack.show(new, kind, begin=lambda: self.tabs.pick(tab))
        self.now_playing(self.now)
        self.back.set_visible(bool(self.trail))

    def scroller(self, w):
        while w and not isinstance(w, Gtk.ScrolledWindow):
            w = w.get_last_child()
        return w

    def redraw(self):
        self.stamp += 1
        s = self.scroller(self.stack.page)
        self.show_page("none", s.get_vadjustment().get_value() if s else 0)

    def search(self):
        if self.find.get_text().strip():
            if self.page != "search":
                self.trail.append(self.page)
                self.page = "search"
            self.show_page()
        elif self.page == "search":
            self.go(self.trail.pop() if self.trail else "home", True)

    # ---- cards
    def show_card(self, s, w=168):
        left = (s["total"] or 0) - (s["seen"] or 0) if "total" in s.keys() else None
        art = Art(w, w * 3 // 2, s["poster"])
        self.arts.setdefault(s["id"], art)
        return card(art, s["name"], str(s["year"] or ""), lambda: self.open_show(s["id"], art),
                    "done" if left == 0 else left if left and s["seen"] else None, lambda: self.show_menu(s["id"]))

    def show_menu(self, id):
        s, eps = self.lib.show(id), self.lib.episodes(id)

        def fav():
            self.lib.like(id)
            self.redraw()

        def seen(v):
            self.lib.mark([e["id"] for e in eps], v)
            self.redraw()
        return [("Play", lambda: self.play_show(id)), ("Remove from favourites" if s["fav"] else "Add to favourites", fav), ("Mark all as watched", lambda: seen(True)),
                ("Mark all as unwatched", lambda: seen(False))]

    def episode_card(self, s, e):
        part = e["pos"] / e["dur"] if e["dur"] else 0
        return card(Art(286, 161, e["thumb"] or s["backdrop"] or s["poster"], part=part), s["name"], f"{place(e)} · {title(e)}" if e["title"] else place(e), lambda: self.play(e), None,
                    lambda: [("Open series", lambda: self.open_show(s["id"])), ("Mark as watched", lambda: (self.lib.mark([e["id"]], True), self.redraw()))])

    def book_card(self, b):
        sub = f"{b['part'] * 100:.0f} % read" if b["last"] else b["author"]
        return card(Art(168, 246, b["cover"], part=b["part"], icon="fin-book-symbolic"), b["title"], sub, lambda: self.read(b), lines=3)

    # ---- pages
    def hero(self, s, e):
        started = e and e["pos"] > 0
        act = button(f"{'Resume' if started else 'Play'} {place(e)}" if e else "Play again", "go", lambda: self.play(e) if e else self.play_show(s["id"]), "fin-play-symbolic")
        words = box(V, text(s["name"], "hero-title"), box(H, act, button("Details", "chip", lambda: self.open_show(s["id"])), gap=9, margin_top=10), valign=FAR, margin_start=28, margin_end=28, margin_bottom=24)
        over = Gtk.Overlay(child=Art(1200, 380, s["backdrop"] or s["poster"], radius=26, fade=True, hexpand=True), margin_start=18, margin_end=18, margin_top=TOP + 4)
        over.add_overlay(words)
        return over

    def home(self):
        page = box(V, gap=22, margin_bottom=120)
        going, new = self.lib.going_on(), self.lib.shows("new")
        if not new:
            page.append(self.empty())
        else:
            s, e = going[0] if going else (lambda s: (s, self.lib.next_episode(s["id"])))(random.Random(int(time.time() // 86400)).choice([x for x in new if "-wide" in (x["backdrop"] or "")] or new))
            page.append(self.hero(s, e))
        if going:
            page.append(Shelf("Continue watching", [self.episode_card(s, e) for s, e in going]))
        page.append(dashboard(self))
        favs = [s for s in new if s["fav"]]
        for name, group in (("Favourites", favs), ("Recently added", new[:18])):
            if group:
                page.append(Shelf(name, [self.show_card(s) for s in group]))
        reading = self.lib.rows("select * from book where last>0 and part<.99 order by last desc limit 10")
        if reading:
            page.append(Shelf("Continue reading", [self.book_card(b) for b in reading]))
        return Flow(page)

    def empty(self):
        return box(V, text("Nothing here yet", "big", xalign=.5), text("Lunoriyfin is reading your folders.", "dim", xalign=.5), gap=6, valign=CENTER, margin_top=160)

    def grid(self, items, make, count):
        flow = Gtk.FlowBox(homogeneous=True, selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=3, max_children_per_line=14, margin_start=20, margin_end=20, valign=START)
        for i in items:
            flow.append(make(i))
            flow.get_last_child().set_focusable(False)
        return flow

    def shows(self):
        sort = self.lib.settings["sort"]

        def sorts():
            self.layer.open(order, menu_box([(n, lambda k=k: (self.lib.save("sort", k), self.redraw()), k == sort) for k, n in SORTS], self.layer))

        def genres():
            self.layer.open(genre, long_menu(menu_box([(g or "All genres", lambda g=g: (setattr(self, "genre", g), self.redraw()), g == self.genre) for g in (None, *self.lib.genres())], self.layer), 440))
        order, genre = button(dict(SORTS)[sort], "chip", sorts, "fin-sort-symbolic"), button(self.genre or "All genres", "chip", genres, "fin-tag-symbolic")
        group = self.lib.shows(sort, self.genre)
        fresh = [x for x in group if not x["seen"] and not x["last"]]
        lucky = button("Surprise me", "chip", lambda: self.open_show(random.choice(fresh)["id"]), "fin-shuffle-symbolic", "Open a series you have not started") if fresh else None
        head = box(H, text("Anime", "big"), text(str(len(group)), "dim", "num", hexpand=True, valign=FAR, margin_bottom=7), lucky, genre, order, gap=10, margin_start=30, margin_end=30, margin_top=TOP + 10, margin_bottom=8)
        return Flow(box(V, head, self.grid(group, self.show_card, len(group)) if group else self.empty(), margin_bottom=120))

    def show_view(self, id):
        s, eps = self.lib.show(id), self.lib.episodes(id)
        if not s or not s["name"]:
            return self.empty()
        e = self.lib.next_episode(id)

        def fav():
            self.lib.like(id)
            self.redraw()

        def seen():
            self.lib.mark([x["id"] for x in eps], s["seen"] < s["total"])
            self.redraw()
        self.poster = Art(190, 285, s["poster"], radius=20, valign=START)
        facts = " · ".join(str(x) for x in (s["year"], f"★ {s['score'] / 10:.1f}" if s["score"] else None, s["genres"].replace(",", ", ")) if x)
        act = button(f"{'Resume' if e and e['pos'] > 0 else 'Play'} {place(e)}" if e else "Play again", "go", lambda: self.play_show(id), "fin-play-symbolic")
        more = button("", "chip heart", lambda: self.layer.open(more, menu_box([("Mark all as unwatched" if s["seen"] == s["total"] else "Mark all as watched", seen)], self.layer)), "fin-more-symbolic", "More")
        words = box(V, text(s["name"], "big", lines=2), text(facts, "dim"), box(H, act, button("", "chip heart", fav, "fin-heart-symbolic" if s["fav"] else "fin-heart-off-symbolic", "Favourite"), more, gap=9, margin_top=12, margin_bottom=14),
                    text(s["about"].replace("\n\n", " "), "about", lines=5, max_width_chars=80, halign=START), gap=4, valign=CENTER, hexpand=True)
        page = box(V, box(H, self.poster, words, gap=30, margin_start=30, margin_end=30, margin_top=TOP + 14), gap=22, margin_bottom=120)
        seasons = list(dict.fromkeys(x["season"] for x in eps))
        first = getattr(self, "season", {}).get(id, e["season"] if e else seasons[0])
        body = box(V, margin_start=21, margin_end=21)
        body.set_overflow(Gtk.Overflow.HIDDEN)
        tabs = Segmented([(n, "Specials" if n == 0 else f"Season {n}") for n in seasons], lambda n: pick(n), first)

        def pick(n):
            self.season = {id: n}
            tabs.pick(n)
            clear(body)
            rows = [x for x in eps if x["season"] == n]

            def fill(some):   # what is visible at once, the rest right after
                for x in some:
                    body.append(self.episode_row(s, x))
            fill(rows[:8])
            rest = iter([[x] for x in rows[8:]])

            def later():
                part = next(rest, None)
                if part and body.get_root() and tabs.chosen == n:
                    fill(part)
                    return True
                return False
            calm.later(later)
        head = box(H, tabs if len(seasons) > 1 else text("Episodes", "section"),
                   text(f"{s['seen'] or 0} of {s['total']} watched", "dim", "small", "num", hexpand=True, xalign=1), gap=12, margin_start=30, margin_end=30)
        page.append(head)
        page.append(body)
        pick(first if first in seasons else seasons[0])
        return Flow(page)

    def episode_row(self, s, e):
        part = e["pos"] / e["dur"] if e["dur"] else 0
        facts = " · ".join(x for x in (f"{length(e['dur'] - e['pos'])} left" if e["pos"] else length(e["dur"]), e["lang"]) if x)
        words = box(V, text(f"{e['num']}  {title(e)}" if e["title"] else title(e), "name", "title"), text(facts, "dim", "small", "num"), gap=2, valign=CENTER, hexpand=True)
        row = Gtk.Button(css_classes=["line", "seen"] if e["seen"] else ["line"], hexpand=True, child=box(H, Art(150, 84, e["thumb"], radius=12, part=part, valign=CENTER), words, gap=16))
        row.connect("clicked", lambda _b: self.play(e))
        if e["about"]:
            row.set_tooltip_text(e["about"])

        def tick():
            self.lib.mark([e["id"]], not e["seen"])
            self.redraw()
        return box(H, row, button("", "tick on" if e["seen"] else "tick", tick, "fin-check-symbolic", "Watched", margin_end=16), gap=8, css=["episode"])

    def songs(self):
        tracks = self.lib.rows("select * from track order by folder, artist collate nocase, title collate nocase")
        if not tracks:
            return Flow(self.empty())
        folders = list(dict.fromkeys(t["folder"] for t in tracks))
        self.folder = getattr(self, "folder", None) if getattr(self, "folder", None) in folders else None
        group = [t for t in tracks if self.folder in (None, t["folder"])]

        def pick(f):
            self.folder = f
            tabs.pick(f)
            group[:] = [t for t in tracks if f in (None, t["folder"])]
            count.set_label(str(len(group)))
            model.splice(0, model.get_n_items(), [Item(t) for t in group])
        tabs, count = Segmented([(f, f or "All") for f in (None, *folders)], pick, self.folder), text(str(len(group)), "dim", "num", hexpand=True, valign=FAR, margin_bottom=7)
        head = box(H, text("Music", "big"), count, tabs, button("New playlist", "chip", lambda: people.name_playlist(self), "fin-list-symbolic"),
                   button("Shuffle all", "chip", lambda: self.music.start(group, random.choice(group), True), "fin-shuffle-symbolic"), gap=10, margin_start=30, margin_end=30, margin_top=TOP + 10, margin_bottom=8)
        view, model = self.song_list(group)
        lists, strip = self.lib.playlists(), box(H, gap=6)
        for p in lists:
            b = Gtk.Button(css_classes=["line"], child=box(H, Art(58, 58, p["cover"], radius=14, tone=p["name"], icon="fin-list-symbolic"), box(V, text(p["name"], "name", max_width_chars=22), text(f"{p['total']} songs" + ("" if p["mine"] else f" · {p['owner']}"), "dim", "small"), valign=CENTER), gap=13, margin_end=10))
            b.connect("clicked", lambda _b, i=p["id"]: self.go(("list", i)))
            strip.append(b)
        strip = Gtk.ScrolledWindow(child=strip, vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.EXTERNAL, margin_start=21, margin_end=21, margin_bottom=8) if lists else None
        self.lists = strip
        return box(V, head, strip, view)

    def song_list(self, group, inside=None):
        model, made = Gio.ListStore(item_type=Item), Gtk.SignalListItemFactory()
        for t in group:
            model.append(Item(t))

        def setup(_f, li):
            li.set_focusable(False)
            row = Gtk.Button(css_classes=["line"], hexpand=True)
            row.art, row.name, row.by, row.time = Art(46, 46, radius=11, icon="fin-note-symbolic"), text("", "name"), text("", "dim", "small"), text("", "dim", "small", "num", margin_end=8)
            row.set_child(box(H, row.art, box(V, row.name, row.by, valign=CENTER, hexpand=True), row.time, gap=14))
            row.connect("clicked", lambda b: self.music.start(group, b.track))
            right_click(row, lambda: people.playlist_items(self, row.track, inside))
            row.more = button("", "round quiet", lambda: self.layer.open(row.more, menu_box(people.playlist_items(self, row.track, inside), self.layer)), "fin-more-symbolic", "Playlists")
            line = box(H, row, row.more, gap=4, css=["episode"], margin_start=22, margin_end=22)
            line.row = row
            li.set_child(line)

        def bind(_f, li):
            row, t = li.get_child().row, li.get_item().data
            row.track = t
            row.art.set(t["cover"], t["title"])
            row.name.set_label(t["title"])
            row.by.set_label(t["artist"] or t["folder"])
            row.time.set_label(clock(t["dur"]))
            self.rows[row] = t["id"]
            mark(row, "now", t["id"] == self.now)
        made.connect("setup", setup)
        made.connect("bind", bind)
        made.connect("unbind", lambda _f, li: self.rows.pop(li.get_child().row, None))
        view = Gtk.ListView(model=Gtk.NoSelection(model=model), factory=made)
        return glide(Gtk.ScrolledWindow(child=view, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)), model

    def playlist(self, id):
        p, group = next((p for p in self.lib.playlists() if p["id"] == id), None), self.lib.playlist(id)
        if not p:
            return Flow(self.empty())

        def gone():
            self.lib.change_playlist(id, delete=True)
            self.stamp += 1
            self.go_back()

        def share():
            self.lib.change_playlist(id, shared=int(not p["shared"]))
            self.redraw()
        more = button("", "chip heart", lambda: self.layer.open(more, menu_box([("Rename…", lambda: people.name_playlist(self, p=p)), ("Stop sharing" if p["shared"] else "Share with everyone", share),
                      ("Delete…", lambda: people.sure(self, f"Delete “{p['name']}”?", gone))], self.layer)), "fin-more-symbolic", "More") if p["mine"] else None
        acts = box(H, button("Play", "go", lambda: self.music.start(group, group[0], False), "fin-play-symbolic"), button("Shuffle", "chip", lambda: self.music.start(group, random.choice(group), True), "fin-shuffle-symbolic"), gap=9, margin_top=10) if group else box(H, gap=9, margin_top=10)
        if more:
            acts.append(more)
        facts = f"{p['total']} songs · {length(p['dur']) or '0 min'}" + (" · shared" if p["shared"] else "") + ("" if p["mine"] else f" · {p['owner']}")
        head = box(H, Art(150, 150, p["cover"], radius=20, tone=p["name"], icon="fin-list-symbolic"), box(V, text(p["name"], "big"), text(facts, "dim"), acts, gap=3, valign=CENTER, hexpand=True), gap=26, margin_start=30, margin_end=30, margin_top=TOP + 10, margin_bottom=16)
        return box(V, head, self.song_list(group, id)[0] if group else text("Right-click a song under Music to add it here.", "dim", margin_start=30))

    def books(self):
        group = sorted(self.lib.rows("select * from book"), key=lambda b: [int(x) if x.isdigit() else x for x in __import__("re").split(r"(\d+)", Path(b["path"]).stem.rpartition(" - ")[2].lower())])
        head = box(H, text("Books", "big"), text(str(len(group)), "dim", "num", valign=FAR, margin_bottom=7), gap=10, margin_start=30, margin_top=TOP + 10, margin_bottom=8)
        return Flow(box(V, head, self.grid(group, self.book_card, len(group)) if group else self.empty(), margin_bottom=120))

    def found(self):
        shows, eps, tracks, books = self.lib.search(self.find.get_text())
        page = box(V, gap=22, margin_top=TOP + 10, margin_bottom=120)
        if shows:
            page.append(Shelf("Anime", [self.show_card(s) for s in shows]))
        if eps:
            page.append(Shelf("Episodes", [self.episode_card(self.lib.show(e["show"]), e) for e in eps]))
        if tracks:
            page.append(Shelf("Music", [card(Art(150, 150, t["cover"], tone=t["title"], icon="fin-note-symbolic"), t["title"], t["artist"], lambda t=t: self.music.start(tracks, t)) for t in tracks]))
        if books:
            page.append(Shelf("Books", [self.book_card(b) for b in books]))
        if not page.get_first_child():
            page.append(box(V, text("Nothing found", "big", xalign=.5), text("Try fewer letters or another word.", "dim", xalign=.5), gap=6, margin_top=150))
        return Flow(page)

    # ---- settings
    def settings_menu(self):
        def flip(name):
            self.lib.save(name, not self.lib.settings[name])
        st = self.lib.settings
        self.layer.open(self.options, box(V, text(self.me["name"], "name", margin_start=14, margin_top=6, margin_bottom=2),
                        menu_box([("Profile", lambda: self.page != "profile" and self.go("profile")), ("Play the next episode by itself", lambda: flip("autoplay"), st["autoplay"]),
                                  ("Skip openings and endings by itself", lambda: flip("autoskip"), st["autoskip"]), ("Sign out", self.sign_out)], self.layer), gap=3, width_request=290))

    # ---- playing and reading
    def play_show(self, id):
        eps = self.lib.episodes(id)
        self.play(self.lib.next_episode(id) or eps[0])

    def play(self, ep):
        from .player import Player
        ep = self.lib.one("select * from ep where id=?", ep["id"])
        if not ep or self.player:
            return
        if not Path(ep["path"]).exists():
            return self.toast("The file is not there any more")
        if self.music.track:
            self.music.rest()
        self.player = Player(self, ep)
        self.root.show(self.player, "up")

    def leave_player(self):
        p, self.player = self.player, None
        if not p:
            return
        if self.window.is_fullscreen():
            self.window.unfullscreen()
        self.awake(False)
        self.mpris.on(None)
        self.window.set_cursor(None)
        self.layer.drop()
        p.close()
        self.redraw()
        self.root.show(self.library, "down")

    def read(self, b):
        from .reader import Reader
        try:
            self.reader = Reader(self, self.lib.one("select * from book where id=?", b["id"]))
        except Exception as e:  # noqa: BLE001  a damaged book
            print("lunoriyfin: book", e)
            return self.toast("This book cannot be opened")
        self.root.show(self.reader, "push")

    def leave_reader(self):
        r, self.reader = self.reader, None
        if r:
            r.close()
            self.layer.drop()
            self.redraw()
            self.root.show(self.library, "pop")

    def fullscreen(self):
        self.window.unfullscreen() if self.window.is_fullscreen() else self.window.fullscreen()

    def awake(self, on):
        if self.cookie:
            self.uninhibit(self.cookie)
            self.cookie = 0
        if on:
            self.cookie = self.inhibit(self.window, Gtk.ApplicationInhibitFlags.IDLE, "Playing a video")

    def set_volume(self, v):
        v = max(0, min(100, v))
        self.lib.save("volume", v)
        for x in (self.music, self.player):
            if x:
                x.volume(v)

    def now_playing(self, id):
        self.now = id
        for row, t in self.rows.items():
            mark(row, "now", t == id)


def main():
    libc = ctypes.CDLL(None)
    libc.mallopt(-8, 2)        # few memory pools: decoding in threads otherwise keeps a lot of freed memory
    libc.mallopt(-3, 131072)   # large blocks go straight back to the system
    GLib.set_prgname(ID)
    GLib.set_application_name("Lunoriyfin")
    sys.exit(App().run(sys.argv))
