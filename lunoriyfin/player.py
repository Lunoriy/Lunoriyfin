"""Watching: the video with its floating glass controls."""
import threading

from gi.repository import Adw, Gdk, GLib, Gtk

from . import intro
from .mpv import Mpv
from .motion import calm, spring
from .parts import CENTER, FAR, START, Slider, V, H, box, button, clock, long_menu, menu_box, place, text, title
from .screen import Screen

BACK = {"Left": -5, "Right": 5, "j": -10, "l": 10, "comma": -.04, "period": .04}


class Player(Gtk.Overlay):
    def __init__(self, app, ep):
        super().__init__(css_classes=["player"])
        self.app, self.lib, self.ep, self.show_row = app, app.lib, None, None
        self.spent = self.pos = self.dur = self.saved = self.alpha = 0
        self.paused, self.closed, self.menus, self.over, self.sleep, self.want, self.at_end, self.skipped = False, False, 0, False, 0, None, False, set()
        self.mpv = Mpv({"vo": "libmpv", "hwdec": "auto-safe", "keep-open": "yes", "volume": self.lib.settings["volume"], "sub-auto": "fuzzy", "audio-file-auto": "no",
                        "demuxer-max-bytes": "64MiB", "demuxer-max-back-bytes": "24MiB", "slang": "de,ger,en,eng", "sub-font": "Adwaita Sans", "sub-border-size": 2.4},
                       {"time-pos": float, "duration": float, "pause": bool, "eof-reached": bool, "volume": float, "speed": float}, self.changed, self.ended, self.loaded)
        self.screen = Screen(self.mpv, self.panels, lambda: self.load(ep))
        calm.later(lambda: self.closed or self.set_child(self.screen))   # the film starts when the player stands still
        self.build()
        self.fade = Adw.TimedAnimation.new(self, 0, 1, 230, Adw.CallbackAnimationTarget.new(self.fading))
        move = Gtk.EventControllerMotion()
        move.connect("motion", self.moved)
        move.connect("leave", lambda *_: self.wake(900))
        self.add_controller(move)
        click = Gtk.GestureClick()
        click.connect("released", self.clicked)
        self.screen.add_controller(click)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", lambda _c, _x, y: self.app.set_volume(self.lib.settings["volume"] - y * 5) or True)
        self.screen.add_controller(wheel)
        self.last = None
        self.wake()

    # ---- controls
    def build(self):
        self.name, self.sub = text("", "name"), text("", "dim", "small")
        self.head = box(H, button("", "round", self.app.leave_player, "fin-left-symbolic", "Back to the library"), box(V, self.name, self.sub, valign=CENTER), gap=8, css=["titlebox"],
                        halign=START, valign=START, margin_start=18, margin_top=16)
        self.head.set_size_request(120, 50)
        self.frame = box(H, Gtk.WindowControls(side=Gtk.PackType.END), css=["titlebox"], halign=FAR, valign=START, margin_end=18, margin_top=16)
        self.line, self.now, self.left = Slider(self.seek), text("0:00", "num", "small", width_chars=6, xalign=1), text("", "num", "small", width_chars=7)
        self.play = button("", "round main", self.toggle, "fin-pause-symbolic", "Play or pause (Space)")
        self.sound = Slider(self.app.set_volume, width_request=96, hexpand=False)
        self.sound.set_range(0, 100)
        self.sound.set_value(self.lib.settings["volume"])
        self.tracks = button("", "round", self.track_menu, "fin-tracks-symbolic", "Sound, subtitles and speed")
        self.list = button("", "round", self.episode_menu, "fin-list-symbolic", "Episodes")
        self.prev = button("", "round", self.previous, "fin-prev-symbolic", "Previous episode (P)")
        self.follow = button("", "round", self.next, "fin-next-symbolic", "Next episode (N)")
        middle = box(H, button("", "round", lambda: self.jump(-10), "fin-back10-symbolic", "10 seconds back (J)"), self.play,
                     button("", "round", lambda: self.jump(10), "fin-on10-symbolic", "10 seconds on (L)"), self.follow, gap=8)
        row = Gtk.CenterBox(start_widget=box(H, Gtk.Image(icon_name="fin-sound-symbolic"), self.sound, gap=10, margin_start=6), center_widget=middle,
                            end_widget=box(H, self.list, self.tracks, button("", "round", self.app.fullscreen, "fin-full-symbolic", "Full screen (F)"), gap=6))
        self.panel = box(V, box(H, self.now, self.line, self.left, gap=12), row, gap=4, css=["controls"])
        self.bottom = Adw.Clamp(maximum_size=860, child=self.panel, valign=FAR, margin_bottom=26, margin_start=24, margin_end=24)
        self.skip = button("", "skip", self.do_skip, halign=FAR, valign=FAR, margin_end=34, margin_bottom=172, visible=False)
        self.osd = text("", "osd", "num", halign=CENTER, valign=START, margin_top=84, visible=False, can_target=False)
        self.shade = Gtk.Box(css_classes=["shade"], valign=START, height_request=130, can_target=False)
        for w in (self.shade, self.head, self.frame, self.bottom, self.skip, self.osd):
            self.add_overlay(w)
        for w in (self.panel, self.head):
            m = Gtk.EventControllerMotion()
            m.connect("enter", lambda *_: setattr(self, "over", True))
            m.connect("leave", lambda *_: setattr(self, "over", False))
            w.add_controller(m)

    def panels(self):
        """Where glass is needed: rectangle, corner radius, strength."""
        out = []
        for w, radius, alpha in ((self.panel, 30, self.alpha), (self.skip, 24, 1), (self.osd, 24, 1)):
            if w.get_visible() and alpha > 0:
                ok, r = w.compute_bounds(self.screen)
                if ok and r.size.width > 8:
                    out.append(((r.origin.x, r.origin.y, r.size.width, r.size.height), radius, alpha))
        return out

    def fading(self, v):
        self.alpha = v
        for w in (self.bottom, self.head, self.frame):
            w.set_opacity(v)
            w.set_can_target(v > .3)
        self.shade.set_opacity(v)
        self.screen.queue_render()

    def reveal(self, on):
        goal = 1 if on else 0
        if self.fade.get_value_to() != goal or self.alpha == 0 and on:
            self.fade.pause()
            self.fade.set_value_from(self.alpha)
            self.fade.set_value_to(goal)
            self.fade.reset()
            self.fade.play()
        self.set_cursor(None if on else Gdk.Cursor.new_from_name("none"))

    def moved(self, _c, x, y):
        if self.last and abs(self.last[0] - x) + abs(self.last[1] - y) < 2:
            return
        self.last = (x, y)
        self.wake()

    def wake(self, wait=2600):
        self.reveal(True)
        if self.sleep:
            GLib.source_remove(self.sleep)
        self.sleep = GLib.timeout_add(wait, self.doze)

    def doze(self):
        if self.paused or self.over or self.app.layer.is_open:
            return True
        self.sleep = 0
        self.reveal(False)
        return False

    def tell(self, words):
        self.osd.set_label(words)
        self.osd.set_visible(True)
        if getattr(self, "osd_wait", 0):
            GLib.source_remove(self.osd_wait)
        self.osd_wait = GLib.timeout_add(900, self.untell)
        GLib.idle_add(lambda: self.screen.queue_render() and False)

    def untell(self):
        self.osd_wait = 0
        self.osd.set_visible(False)
        self.screen.queue_render()
        return False

    # ---- what the desktop shows
    title = property(lambda s: title(s.ep))
    artist = property(lambda s: s.show_row["name"])
    album = property(lambda s: place(s.ep))
    cover = property(lambda s: s.show_row["poster"])
    length = property(lambda s: s.dur)
    playing = property(lambda s: not s.paused)
    key = property(lambda s: s.ep["path"])

    def position(self):
        return self.pos

    # ---- playing
    def load(self, ep):
        self.store()
        self.ep, self.show_row, self.pos, self.dur, self.at_end, self.skipped = ep, self.lib.show(ep["show"]), 0, ep["dur"], False, set()
        self.want = ep["pos"] if ep["pos"] > 15 and ep["pos"] < (ep["dur"] or 1e9) * .95 else 0
        self.name.set_label(self.show_row["name"])
        self.sub.set_label(f"{place(ep)} · {title(ep)}" if ep["title"] else title(ep) if ep["season"] == 0 else f"Season {ep['season']}, episode {ep['num']}")
        self.follow.set_sensitive(bool(self.lib.after(ep)))
        self.prev.set_sensitive(bool(self.lib.before(ep)))
        self.offer(None)
        self.mpv["start"] = self.want
        self.mpv.do("loadfile", ep["path"])
        self.mpv["pause"] = False
        self.app.mpris.on(self)
        threading.Thread(target=self.learn, args=(ep, self.lib.after(ep)), daemon=True).start()

    def learn(self, ep, then):
        """Look for opening and ending of this episode and already of the next one."""
        for e in filter(None, (ep, then)):
            if not e["marked"] and not self.closed:
                try:
                    intro.search(self.lib, e)
                except Exception as error:  # noqa: BLE001  comfort only, the film goes on without it
                    print("lunoriyfin: intro", error)
                if e is ep:
                    GLib.idle_add(lambda: self.ep["id"] == ep["id"] and setattr(self, "ep", self.lib.one("select * from ep where id=?", ep["id"])) and False)

    def loaded(self):
        self.app.mpris.tell()

    def changed(self, name, value):
        if self.closed:
            return
        if name == "time-pos" and value is not None:
            if 0 < value - self.pos < 2:
                self.spent += value - self.pos
            self.pos = value
            if self.alpha > 0:
                self.line.show_at(value, self.dur)
                self.now.set_label(clock(value))
                self.left.set_label("-" + clock(self.dur - value))
            if abs(value - self.saved) > 8:
                self.saved = value
                self.store()
            self.check()
        elif name == "duration" and value:
            self.dur = value
        elif name == "pause":
            self.paused = bool(value)
            self.play.get_child().set("fin-play-symbolic" if value else "fin-pause-symbolic")
            self.app.awake(not value)
            self.app.mpris.tell()
            self.wake()
        elif name == "eof-reached" and value and not self.at_end:
            self.at_end = True
            self.lib.progress(self.ep["id"], self.dur, self.dur)
            follow = self.lib.after(self.ep)
            if follow and self.lib.settings["autoplay"]:
                self.load(follow)
            else:
                self.app.leave_player()

    def ended(self, reason):
        if reason == 4 and not self.closed:
            self.app.toast("This file cannot be played")
            self.app.leave_player()

    def check(self):
        e, p = self.ep, self.pos
        kind = None
        if e["intro_a"] is not None and e["intro_a"] <= p < e["intro_b"] - 3:
            kind = "intro"
        elif p >= (e["outro_a"] if e["outro_a"] else self.dur - 20) and self.dur > 60 and self.lib.after(e):
            kind = "outro"
        if kind and self.lib.settings["autoskip"] and kind not in self.skipped and (kind == "intro" or e["outro_a"]):
            self.skipped.add(kind)
            self.offer(kind)
            return self.do_skip()
        self.offer(kind)

    def offer(self, kind):
        if kind != getattr(self, "offered", None):
            self.offered = kind
            self.skip.set_visible(bool(kind))
            if kind:
                self.skip.get_child().set_label("Skip opening" if kind == "intro" else "Next episode")
            GLib.idle_add(lambda: self.screen.queue_render() and False)

    def do_skip(self):
        if self.offered == "intro":
            self.seek(self.ep["intro_b"])
        elif self.offered == "outro":
            self.lib.progress(self.ep["id"], self.dur, self.dur)
            self.pos = 0
            self.load(self.lib.after(self.ep))

    def store(self):
        self.lib.log("video", self.spent)
        self.spent = 0
        if self.ep and self.pos > 0 and self.dur:
            self.lib.progress(self.ep["id"], self.pos, self.dur)

    def toggle(self):
        self.mpv["pause"] = not self.paused

    def seek(self, to):
        self.pos = to
        self.mpv.do("seek", max(0, to), "absolute+exact")
        self.app.mpris.jumped()

    def jump(self, by):
        to = max(0, min(self.dur - 1, self.pos + by))
        self.seek(to)
        if abs(by) >= 1:
            self.tell(clock(to))

    def next(self):
        if e := self.lib.after(self.ep):
            self.load(e)

    def previous(self):
        if self.pos > 20:
            return self.seek(0)
        if e := self.lib.before(self.ep):
            self.load(e)

    def volume(self, v):
        self.mpv["volume"] = v
        self.sound.show_at(v, 0)
        self.tell(f"Volume {round(v)}")

    # ---- menus
    def track_menu(self):
        n, parts = int(self.mpv["track-list/count"] or 0), {"audio": [], "sub": []}
        for i in range(n):
            kind = self.mpv[f"track-list/{i}/type"]
            if kind in parts:
                id, lang, name = (self.mpv[f"track-list/{i}/{x}"] for x in ("id", "lang", "title"))
                label = " · ".join(x for x in (name, None if lang in (None, "und") else lang.upper()) if x) or f"Track {id}"
                parts[kind].append((label, lambda k=kind, id=id: self.mpv.__setitem__("aid" if k == "audio" else "sid", id), self.mpv[f"track-list/{i}/selected"] == "yes"))
        pop, inner = self.app.layer, box(V, gap=4, width_request=230)
        if parts["sub"]:
            parts["sub"].insert(0, ("Off", lambda: self.mpv.__setitem__("sid", "no"), self.mpv["sid"] in (None, "no")))
        now = float(self.mpv["speed"] or 1)
        speeds = [(f"{s:g}×", lambda s=s: self.mpv.__setitem__("speed", s), abs(now - s) < .01) for s in (.75, 1, 1.25, 1.5, 2)]
        for name, items in (("Sound", parts["audio"]), ("Subtitles", parts["sub"]), ("Speed", speeds)):
            if items:
                inner.append(text(name, "dim", "small", margin_start=12, margin_top=5))
                inner.append(menu_box(items, pop))
        pop.open(self.tracks, inner)

    def episode_menu(self):
        pop, mine = self.app.layer, [e for e in self.lib.episodes(self.ep["show"]) if e["season"] == self.ep["season"]]
        items = menu_box([(f"{e['num']}  {title(e)}", lambda e=e: self.load(e), e["id"] == self.ep["id"]) for e in mine], pop)
        pop.open(self.list, long_menu(items, 420, 340))

    # ---- hands
    def clicked(self, g, n, _x, _y):
        if n == 2:
            self.app.fullscreen()
        self.toggle()

    def key_pressed(self, key, _state):
        name = Gdk.keyval_name(key) or ""
        low = name.lower() if len(name) == 1 else name
        if low in BACK:
            self.jump(BACK[low])
        elif low in ("space", "k"):
            self.toggle()
        elif low in ("Up", "Down"):
            self.app.set_volume(self.lib.settings["volume"] + (5 if low == "Up" else -5))
        elif low in ("f", "F11"):
            self.app.fullscreen()
        elif low == "Escape":
            self.app.fullscreen() if self.app.window.is_fullscreen() else self.app.leave_player()
        elif low == "n":
            self.next()
        elif low == "p":
            self.previous()
        elif low == "m":
            self.mpv.do("cycle", "mute")
        elif low == "s" and self.offered:
            self.do_skip()
        elif low in ("a", "c"):
            self.mpv.do("cycle", "aid" if low == "a" else "sid")
            self.tell("Sound track" if low == "a" else "Subtitles")
        else:
            return False
        return True

    def close(self):
        """Take the picture out first, then let go of mpv."""
        if self.closed:
            return
        self.store()
        self.closed = True
        for t in (self.sleep, getattr(self, "osd_wait", 0)):
            if t:
                GLib.source_remove(t)
        self.sleep = self.osd_wait = 0
        self.fade.pause()
        self.set_child(None)
        self.mpv.close()
