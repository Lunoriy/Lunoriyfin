"""Listening: the queue and the island at the bottom of the window."""
import random
import time

from gi.repository import Gtk

from .mpv import Mpv
from .parts import CENTER, FAR, H, V, Art, Slider, box, button, menu_box, text


class Music:
    def __init__(self, app):
        self.app, self.lib, self.mpv, self.queue, self.at, self.track = app, app.lib, None, [], 0, None
        self.failed = self.spent = 0
        self.pos, self.playing, self.mixed, self.again, self.jumping = 0, False, False, False, False
        self.build()

    def build(self):
        self.art = Art(48, 48, radius=13, icon="fin-note-symbolic", valign=CENTER)
        self.name, self.by = text("", "name", max_width_chars=1, width_request=190), text("", "dim", "small", max_width_chars=1)
        self.play = button("", "round main", self.toggle, "fin-play-symbolic", "Play or pause")
        self.more = button("", "round", self.menu, "fin-more-symbolic", "Shuffle, repeat, stop")
        self.line = Slider(self.seek, width_request=200)
        self.row = row = box(H, self.art, box(V, self.name, self.by, valign=CENTER), button("", "round", self.previous, "fin-prev-symbolic", "Previous song"), self.play,
                  button("", "round", self.next, "fin-next-symbolic", "Next song"), self.line, self.more, gap=9, css=["island"])
        self.island = Gtk.Revealer(child=box(H, row, margin_bottom=18, margin_top=8, margin_start=20, margin_end=20), transition_type=Gtk.RevealerTransitionType.SLIDE_UP, transition_duration=320,
                                   halign=CENTER, valign=FAR)

    title = property(lambda s: s.track["title"])
    artist = property(lambda s: s.track["artist"])
    album = property(lambda s: s.track["album"] or s.track["folder"])
    cover = property(lambda s: s.track["cover"])
    length = property(lambda s: s.track["dur"])
    key = property(lambda s: s.track["path"])

    def position(self):
        return self.pos

    def start(self, tracks, first, mixed=None):
        if mixed is not None:
            self.mixed = mixed
        self.order = list(tracks)
        self.queue = list(tracks)
        if self.mixed:
            rest = [t for t in tracks if t["id"] != first["id"]]
            random.shuffle(rest)
            self.queue = [first, *rest]
        self.go(next(i for i, t in enumerate(self.queue) if t["id"] == first["id"]))

    def go(self, i, pos=0, run=True):
        if not self.queue:
            return
        self.at, self.track, self.pos = i % len(self.queue), self.queue[i % len(self.queue)], pos
        self.name.set_label(self.track["title"])
        self.by.set_label(self.track["artist"] or self.track["folder"])
        self.art.set(self.track["cover"], self.track["title"])
        self.island.set_reveal_child(True)
        self.app.now_playing(self.track["id"])
        self.line.touched = 0
        self.line.show_at(pos, self.track["dur"])
        if not run:   # only shown, the player itself starts with the first press
            self.playing = False
            return self.play.get_child().set("fin-play-symbolic")
        if not self.mpv:
            self.mpv = Mpv({"vid": "no", "vo": "null", "volume": self.lib.settings["volume"]}, {"time-pos": float, "pause": bool}, self.changed, self.ended)
        self.mpv.do("loadfile", self.track["path"], "replace", "-1", f"start={pos:.1f}")
        self.mpv["pause"] = False
        self.playing = True
        self.lib.hear(self.track["id"])
        self.app.mpris.on(self)
        self.keep()

    def changed(self, name, value):
        if name == "time-pos" and value is not None:
            if int(value) != int(self.pos) or self.pos == 0:
                self.line.show_at(value, self.track["dur"])
            if 0 < value - self.pos < 2:
                self.spent += value - self.pos
            if self.spent > 30:
                self.flush()
            self.pos = value
            if value > 1:
                self.failed = 0
        elif name == "pause":
            self.playing = not value
            self.play.get_child().set("fin-play-symbolic" if value else "fin-pause-symbolic")
            self.app.mpris.tell()

    def ended(self, reason):
        if reason == 4:   # one broken file is skipped, several in a row mean that something else is wrong
            self.failed += 1
            if self.failed > 2 or len(self.queue) < 2:
                self.app.toast("Music cannot be played right now")
                return self.stop()
        if reason in (0, 4):
            self.go(self.at if self.again and reason == 0 else self.at + 1)

    def toggle(self):
        if self.mpv:
            self.mpv["pause"] = self.playing
            self.keep()
        elif self.track:
            self.go(self.at, self.pos)

    def keep(self):
        """Where this person is, also for the next start and for their phone."""
        if self.track and self.app.me:
            self.lib.save("queue", {"tracks": [t["id"] for t in self.queue[:500]], "id": self.track["id"], "pos": int(self.pos)})

    def back(self):
        q = self.lib.settings.get("queue")
        if q and q["tracks"] and not self.track:
            known = {t["id"]: t for t in self.lib.rows("select * from track")}
            self.queue = self.order = [known[i] for i in q["tracks"] if i in known]
            at = next((i for i, t in enumerate(self.queue) if t["id"] == q["id"]), None)
            if at is not None:
                self.go(at, q["pos"], False)

    def rest(self):
        """Silent, but still at the same place."""
        self.flush()
        self.playing = False
        self.play.get_child().set("fin-play-symbolic")
        if self.mpv:
            self.mpv.close()
            self.mpv = None
        self.app.mpris.on(None)

    def leave(self):
        self.rest()
        self.island.set_reveal_child(False)
        self.track, self.queue = None, []

    def pause(self):
        if self.playing:
            self.toggle()

    def next(self):
        self.go(self.at + 1)

    def previous(self):
        self.seek(0) if self.pos > 5 else self.go(self.at - 1)

    def seek(self, to):
        self.pos = max(0, to)
        if not self.mpv:
            return
        self.mpv.do("seek", self.pos, "absolute")
        self.app.mpris.jumped()

    def shuffle(self):
        self.mixed = not self.mixed
        rest = [t for t in self.order if t["id"] != self.track["id"]]
        if self.mixed:
            random.shuffle(rest)
            self.queue, self.at = [self.track, *rest], 0
        else:
            self.queue, self.at = self.order, next(i for i, t in enumerate(self.order) if t["id"] == self.track["id"])

    def repeat(self):
        self.again = not self.again

    def volume(self, v):
        if self.mpv:
            self.mpv["volume"] = v

    def menu(self):
        pop = self.app.layer
        loud = Slider(self.app.set_volume)
        loud.set_range(0, 100)
        loud.set_value(self.lib.settings["volume"])
        pop.open(self.more, box(V, box(H, Gtk.Image(icon_name="fin-sound-symbolic"), loud, gap=10, margin_start=14, margin_end=14, margin_top=6, margin_bottom=4),
                                menu_box([("Shuffle", self.shuffle, self.mixed), ("Repeat this song", self.repeat, self.again), ("Add to playlist…", self.collect), ("Stop", self.stop)], pop), width_request=230))

    def flush(self):
        self.lib.log("music", self.spent)
        self.spent = 0
        self.keep()

    def collect(self):
        from .people import playlist_items
        self.app.layer.open(self.more, menu_box(playlist_items(self.app, self.track), self.app.layer))

    def stop(self):
        self.leave()
        self.lib.save("queue", None)
        self.app.now_playing(None)
