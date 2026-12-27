"""The small glass tiles on the home page: what was watched, heard and read."""
import datetime
import math

import cairo  # noqa: F401  needed for append_cairo
from gi.repository import Graphene, Gtk

from .motion import spring
from .parts import CENTER, H, V, Art, box, button, length, text


class Drawn(Gtk.Widget):
    """Draws itself in once with a spring."""
    __gtype_name__ = "FinDrawn"

    def __init__(self, w, h, **kw):
        super().__init__(**kw)
        self.w, self.h, self.p, self.begun = w, h, 0, False
        self.connect("map", lambda _w: self.begin())

    def begin(self):
        if not self.begun:
            self.begun = True
            spring(self, self.step, damping=.9, stiffness=70)

    def step(self, v):
        self.p = v
        self.queue_draw()

    def do_measure(self, way, _s):
        n = self.w if way == H else self.h
        return n, n, -1, -1

    def do_snapshot(self, s):
        w, h = self.get_width(), self.get_height()
        self.draw(s.append_cairo(Graphene.Rect().init(0, 0, w, h)), w, h)


class Ring(Drawn):
    __gtype_name__ = "FinRing"

    def __init__(self, part, size=60, **kw):
        super().__init__(size, size, **kw)
        self.part = part

    def draw(self, c, w, h):
        c.set_line_width(6)
        c.set_line_cap(1)
        c.set_source_rgba(1, 1, 1, .16)
        c.arc(w / 2, h / 2, w / 2 - 5, 0, 7)
        c.stroke()
        if self.part > 0:
            c.set_source_rgba(1, 1, 1, .95)
            c.arc(w / 2, h / 2, w / 2 - 5, -math.pi / 2, -math.pi / 2 + max(.02, min(1, self.part * self.p)) * 2 * math.pi)
            c.stroke()


class Week(Drawn):
    """Minutes per day; today is bright."""
    __gtype_name__ = "FinWeek"

    def __init__(self, days):
        super().__init__(116, 60)
        self.days = days   # [(letter, seconds)]
        self.set_tooltip_text("\n".join(f"{n}: {length(s) or '0 min'}" for n, s in days))

    def draw(self, c, w, h):
        most, wide = max([s for _n, s in self.days] + [1800]), 9
        c.set_font_size(10)
        for i, (name, secs) in enumerate(self.days):
            x, room, today = i * (w - wide) / 6, h - 15, i == 6
            for tall, light in ((room, .10), (max(wide, room * secs / most * self.p) if secs else 0, .95 if today else .5)):
                if tall <= 0:
                    continue
                r, y = wide / 2, room - tall
                c.new_sub_path()
                c.arc(x + r, y + r, r, math.pi, 0)
                c.arc(x + r, y + tall - r, r, 0, math.pi)
                c.close_path()
                c.set_source_rgba(1, 1, 1, light)
                c.fill()
            c.set_source_rgba(1, 1, 1, .95 if today else .6)
            c.move_to(x + r - c.text_extents(name[0]).x_advance / 2, h - 2)
            c.show_text(name[0])


def tile(act, tip, *kids, gap=14):
    b = Gtk.Button(css_classes=["tile"], child=box(H, *kids, gap=gap, valign=CENTER), hexpand=True)
    b.set_tooltip_text(tip) if tip else None
    b.connect("clicked", lambda _b: act())
    return b


def words(big, small):
    return box(V, text(big, "figure", "num", max_width_chars=1), text(small, "dim", "small", max_width_chars=1), gap=1, valign=CENTER, hexpand=True)


def dashboard(app):
    lib, today, tiles = app.lib, datetime.date.today(), []
    past = [today - datetime.timedelta(days=6 - i) for i in range(7)]
    logged = {(r["day"], r["kind"]): r["secs"] for r in lib.rows("select * from day where day>=?", past[0].isoformat())}

    def total(kind):
        return sum(logged.get((d.isoformat(), kind), 0) for d in past)
    watched = [(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[d.weekday()], logged.get((d.isoformat(), "video"), 0)) for d in past]
    tiles.append(tile(lambda: app.go("shows"), None, words(length(total("video")) or "0 min", "This week"), Week(watched)))

    n, seen = lib.one("select count(*), coalesce(sum(seen),0) from ep")
    if n:
        ring = Gtk.Overlay(child=Ring(seen / n), valign=CENTER)
        ring.add_overlay(text(f"{seen / n * 100:.0f}%", "small", "num", xalign=.5, halign=CENTER, valign=CENTER))
        tiles.append(tile(lambda: app.go("shows"), None, ring, words(f"{seen} of {n}", "Episodes")))

    song = lib.one("select * from track where plays>0 order by plays desc, last desc")
    if song:
        tiles.append(tile(lambda: app.music.start(lib.rows("select * from track where plays>0 order by plays desc"), song), "Play your favourites", Art(60, 60, song["cover"], radius=14, icon="fin-note-symbolic", valign=CENTER),
                          words(song["title"], "Most played")))
    elif lib.one("select 1 from track"):
        some = lib.rows("select * from track where coalesce(cover,'')<>'' order by random() limit 1") or lib.rows("select * from track limit 1")
        tiles.append(tile(lambda: app.music.start(lib.rows("select * from track"), some[0], True), "Shuffle everything", Art(60, 60, some[0]["cover"], radius=14, icon="fin-note-symbolic", valign=CENTER),
                          words("Shuffle", "Music")))

    book = lib.one("select * from book where last>0 and part<.99 order by last desc") or lib.one("select * from book where last=0 order by path")
    if book:
        ring = Gtk.Overlay(child=Ring(book["part"]), valign=CENTER)
        ring.add_overlay(text(f"{book['part'] * 100:.0f}%", "small", "num", xalign=.5, halign=CENTER, valign=CENTER))
        tiles.append(tile(lambda: app.read(book), book["title"], ring, words("Reading" if book["last"] else "Read", book["title"].split(" of ", 1)[-1])))

    return box(H, *tiles, css=["glass", "dash"], margin_start=30, margin_end=30, homogeneous=True)
