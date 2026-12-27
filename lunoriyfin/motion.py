"""Everything that moves: springs like on an iPhone. Nothing here runs while the window is still."""
import gc
import math
import time
from collections import deque

from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk

V, H = Gtk.Orientation.VERTICAL, Gtk.Orientation.HORIZONTAL


class Calm:
    """Work that may wait does so until nothing moves, then goes on in small bites: one per frame."""

    def __init__(self):
        self.moving, self.jobs, self.on = 0, deque(), False
        gc.disable()   # Python tidies up in calm moments only, it would cost a few frames
        self.tidy = 0

    def begin(self):
        self.moving += 1

    def end(self):
        self.moving -= 1
        if not self.moving:
            self.go()
            if self.tidy:
                GLib.source_remove(self.tidy)
            self.tidy = GLib.timeout_add(1200, self.clean)

    def clean(self):
        self.tidy = 0
        if not self.moving:
            gc.collect()
        return False

    def later(self, job):
        """job() returns True to be called again."""
        self.jobs.append(job)
        self.go()

    def go(self):
        if self.jobs and not self.on and not self.moving:
            self.on = True
            GLib.timeout_add(5, self.bite)

    def bite(self):
        end = time.perf_counter() + .003
        while self.jobs and not self.moving:
            job = self.jobs.popleft()
            if job():
                self.jobs.append(job)
            if time.perf_counter() > end:
                break
        self.on = bool(self.jobs) and not self.moving
        return self.on


calm = Calm()


def spring(widget, step, a=0, b=1, damping=1, stiffness=260, done=None, speed=0):
    """damping 1 glides to its place, below 1 it swings a little past it."""
    s = Adw.SpringAnimation.new(widget, a, b, Adw.SpringParams.new(damping, 1, stiffness), Adw.CallbackAnimationTarget.new(step))
    s.set_epsilon(.002)
    s.set_initial_velocity(speed)
    calm.begin()
    s.busy = True

    def over(*_):
        if s.busy:
            s.busy = False
            calm.end()
    s.connect("notify::state", lambda *_: over() if s.get_state() != Adw.AnimationState.PLAYING and s.begun else None)
    if done:
        s.connect("done", lambda _a: done())
    s.begun = False
    s.play()
    s.begun = True
    if s.get_state() != Adw.AnimationState.PLAYING:   # animations are switched off or the widget is hidden
        over()
    return s


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def rounded(r, radius):
    f = Gsk.RoundedRect()
    f.init_from_rect(r, radius)
    return f


def scaled(s, k, x, y):
    s.translate(Graphene.Point().init(x, y))
    s.scale(k, k)
    s.translate(Graphene.Point().init(-x, -y))


def shoot(parent, child, pad=0):
    """A finished picture of a widget on the graphics card. Moving that is free, moving the widget would draw every letter anew in every frame."""
    native, (ok, at) = parent.get_native(), child.compute_bounds(parent)
    w, h = at.size.width + 2 * pad, at.size.height + 2 * pad   # with its padding, which get_width leaves out, and room for a shadow
    if not native or not ok or w < 1 or h < 1:
        return None
    k, s = native.get_surface().get_scale(), Gtk.Snapshot()
    s.scale(k, k)
    s.translate(Graphene.Point().init(pad - at.origin.x, pad - at.origin.y))   # the picture begins where the widget begins
    parent.snapshot_child(child, s)
    node = s.to_node()
    return native.get_renderer().render_texture(node, rect(0, 0, round(w * k), round(h * k))) if node else None


class Holder(Gtk.Widget):
    """A widget that lays out children itself."""
    __gtype_name__ = "FinHolder"

    def children(self):
        k = self.get_first_child()
        while k:
            n = k.get_next_sibling()
            yield k
            k = n

    def do_dispose(self):
        for k in list(self.children()):
            k.unparent()


class Stage(Holder):
    """Shows one page and lets the next one glide in. Pages marked with keep = True stay ready for the next time."""
    __gtype_name__ = "FinStage"

    def __init__(self):
        super().__init__(hexpand=True, vexpand=True, overflow=Gtk.Overflow.HIDDEN)
        self.page = self.old = self.anim = self.pending = None
        self.p, self.kind, self.shots = 1, "none", None

    def do_measure(self, way, size):
        m = self.page.measure(way, size) if self.page else (0, 0, -1, -1)
        return m[0], m[1], -1, -1

    def do_size_allocate(self, w, h, _b):
        for k in (self.old, self.page):
            if k:
                k.allocate(w, h, -1, None)

    def show(self, page, kind="none", stiffness=230, begin=None):
        if self.pending or self.anim:
            self.end()
        if page is self.page:
            return begin and begin()
        self.old, self.page, self.kind = self.page, page, kind
        page.set_can_target(True)   # it may have been switched off when it left last time
        if page.get_parent() is not self:
            page.set_parent(self)
        page.set_child_visible(True)
        self.queue_resize()
        if self.old:
            self.old.set_can_target(False)
        if kind == "none" or not self.old:
            self.finish()
            return begin and begin()
        # first everything gets its place and is drawn once unseen, only then it starts to move
        self.p, frames = 0, [0]
        token = self.pending = object()
        calm.begin()

        def ready(_w, _c):
            if self.pending is not token:
                return False
            frames[0] += 1
            self.queue_draw()
            if frames[0] < 3 or page.get_width() < 1 and frames[0] < 30:
                return True
            self.pending = None
            self.shots = [shoot(self, self.old), shoot(self, self.page)]
            self.anim = spring(self, self.step, stiffness=stiffness, done=self.finish)
            calm.end()
            if begin:
                begin()
            return False
        self.add_tick_callback(ready)

    def end(self):
        if self.pending:
            self.pending = None
            calm.end()
        if self.anim:
            self.anim.skip()
        else:
            self.finish()

    def drop(self, page):
        """A kept page that is out of date."""
        page.keep = False
        if page not in (self.page, self.old) and page.get_parent() is self:
            page.unparent()

    def step(self, v):
        self.p = v
        self.queue_draw()

    def finish(self):
        self.p, self.anim, self.shots = 1, None, None
        if self.old:
            if getattr(self.old, "keep", False):
                self.old.set_child_visible(False)
            else:
                self.old.unparent()
            self.old = None
        self.queue_draw()

    def do_snapshot(self, s):
        w, h, p = self.get_width(), self.get_height(), self.p
        if not self.shots:
            page = self.old if self.pending else self.page
            if page:
                self.snapshot_child(page, s)
            return
        full, (old, new) = rect(0, 0, w, h), self.shots
        if self.kind in ("up", "down"):   # films stay solid: they slide over the library instead of fading
            below, above, y = (old, new, h * (1 - p)) if self.kind == "up" else (new, old, h * p)
            if below:
                s.append_texture(below, full)
            if above:
                s.append_texture(above, rect(0, y, w, h))
            return
        for shot, fresh in ((old, False), (new, True)):
            alpha = max(0, min(1, p * 1.5 - .1 if fresh else 1 - p * 2.2))
            if not shot or alpha <= 0:
                continue
            away = 1 - p if fresh else p
            s.save()
            if self.kind in ("left", "right"):
                s.translate(Graphene.Point().init(away * 70 * (1 if (self.kind == "right") == fresh else -1), 0))
            else:
                scaled(s, 1 - away * .07 if (self.kind == "push") == fresh else 1 + away * .07, w / 2, h / 2)
            s.push_opacity(alpha)
            s.append_texture(shot, full)
            s.pop()
            s.restore()


class Glyph(Gtk.Widget):
    """A symbol that shrinks away while the next one grows, when it is changed."""
    __gtype_name__ = "FinGlyph"

    def __init__(self, name, size=18):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.name, self.old, self.size, self.p, self.anim = name, None, size, 1, None

    def do_measure(self, _w, _s):
        return self.size, self.size, -1, -1

    def set(self, name):
        if name == self.name:
            return
        self.old, self.name = self.name, name
        self.anim = spring(self, self.step, damping=.72, stiffness=420)

    def step(self, v):
        self.p = v
        self.queue_draw()

    def do_snapshot(self, s):
        w, h, size = self.get_width(), self.get_height(), self.size
        for name, k, alpha in ((self.old, 1 - self.p * .6, 1 - self.p * 2), (self.name, .45 + self.p * .55, self.p * 1.6 if self.old else 1)):
            if not name or alpha <= 0:
                continue
            icon = Gtk.IconTheme.get_for_display(self.get_display()).lookup_icon(name, None, size, self.get_scale_factor(), Gtk.TextDirection.NONE, Gtk.IconLookupFlags.FORCE_SYMBOLIC)
            s.save()
            scaled(s, k, w / 2, h / 2)
            s.translate(Graphene.Point().init((w - size) / 2, (h - size) / 2))
            s.push_opacity(min(1, alpha))
            icon.snapshot_symbolic(s, size, size, [self.get_color()])
            s.pop()
            s.restore()


class Segmented(Gtk.Box):
    """Row of choices; the light behind the chosen one slides over to the next."""
    __gtype_name__ = "FinSegmented"

    def __init__(self, items, act, chosen=None):
        super().__init__(css_classes=["pill"], valign=Gtk.Align.CENTER)
        self.buttons, self.chosen, self.here, self.start, self.p, self.anim = {}, chosen, None, None, 1, None
        for key, label, *icon in items:
            inner = Gtk.Box(spacing=7, halign=Gtk.Align.CENTER)
            if icon:
                inner.append(Gtk.Image(icon_name=icon[0], pixel_size=16))
            inner.append(Gtk.Label(label=label))
            b = Gtk.Button(child=inner)
            b.connect("clicked", lambda _b, k=key: act(k))
            self.buttons[key] = b
            self.append(b)

    def pick(self, key):
        if key == self.chosen:
            return
        self.start, self.chosen, self.p = self.here, key, 0
        self.anim = spring(self, self.step, damping=.8, stiffness=300)

    def step(self, v):
        self.p = v
        self.queue_draw()

    def do_snapshot(self, s):
        b = self.buttons.get(self.chosen)
        if b:
            _ok, r = b.compute_bounds(self)
            goal = (r.origin.x, r.origin.y, r.size.width, r.size.height)
            a = self.start or goal
            self.here = x, y, w, h = [i + (j - i) * self.p for i, j in zip(a, goal)]
            stretch = math.sin(max(0, min(1, self.p)) * math.pi) * 5 if self.start else 0
            area = rect(x - stretch, y + stretch * .35, w + stretch * 2, h - stretch * .7)
            f = rounded(area, area.size.height / 2)
            s.append_outset_shadow(f, Gdk.RGBA(0, .03, .12, .22), 0, 2, 0, 8)
            s.push_rounded_clip(f)
            s.append_color(Gdk.RGBA(1, 1, 1, .24), area)
            s.pop()
            s.append_inset_shadow(f, Gdk.RGBA(1, 1, 1, .5), 0, 1, 0, 1)
            s.append_border(f, [.8] * 4, [Gdk.RGBA(1, 1, 1, .2)] * 4)
        Gtk.Box.do_snapshot(self, s)


class Layer(Holder):
    """Above everything: glass menus that grow out of what was pressed, and covers on their way to another page."""
    __gtype_name__ = "FinLayer"

    def __init__(self):
        super().__init__(hexpand=True, vexpand=True, can_target=False, can_focus=True)
        self.panel = self.anim = self.closing = self.flight = None
        self.sheet = False
        self.p, self.spot, self.stage, self.shot = 1, (0, 0, 0, 0), None, None
        out = Gtk.GestureClick(button=0)
        out.connect("pressed", self.outside)
        self.add_controller(out)

    is_open = property(lambda s: bool(s.panel) and not s.closing)

    def open(self, anchor, content, point=None):
        """Without an anchor it is a sheet in the middle of the window."""
        self.drop()
        ok, r = (anchor or self).compute_bounds(self)
        self.sheet = anchor is None
        self.spot = (r.origin.x + point[0], r.origin.y + point[1], 1, 1) if point else (r.origin.x, r.origin.y, r.size.width, r.size.height)
        self.panel = Gtk.Box(orientation=V, css_classes=["menu"], overflow=Gtk.Overflow.HIDDEN)
        self.panel.append(content)
        self.panel.set_parent(self)
        self.set_can_target(True)
        self.p, panel = 0, self.panel

        def ready(_w, _c):
            if self.panel is not panel or not panel.get_width():
                return self.panel is panel
            self.shot = shoot(self, panel, 60)
            self.anim = spring(self, self.step, damping=.84, stiffness=420, done=self.settle)
            return False
        self.add_tick_callback(ready)

    def grown(self):
        return .86 + .14 * self.p if self.sheet else .3 + .7 * self.p

    def settle(self):
        self.shot = None
        self.queue_draw()

    def pane(self):
        """Where the menu is right now, for the glass below it."""
        if not self.panel or not self.panel.get_width() or self.p <= 0:
            return None
        _ok, r = self.panel.compute_bounds(self)
        k, (ox, oy) = self.grown(), self.origin
        return ox + (r.origin.x - ox) * k, oy + (r.origin.y - oy) * k, r.size.width * k, r.size.height * k

    def popdown(self):
        if self.panel and not self.closing:
            self.closing = True
            self.set_can_target(False)
            if self.anim:
                self.anim.pause()
            self.shot = shoot(self, self.panel, 60)
            self.anim = spring(self, self.step, self.p, 0, stiffness=700, done=self.drop)

    def drop(self):
        if self.anim:
            self.anim.pause()
        if self.panel:
            self.panel.unparent()
        self.panel = self.anim = self.closing = self.shot = None
        self.set_can_target(False)
        self.queue_draw()

    def step(self, v):
        self.p = v
        self.queue_draw()

    def outside(self, _g, _n, x, y):
        w = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        if w is self or w is None:
            self.popdown()

    def do_measure(self, _w, _s):
        return 0, 0, -1, -1

    def do_size_allocate(self, w, h, _b):
        if not self.panel:
            return
        pw = min(self.panel.measure(H, -1)[1], w - 24)
        ph = min(self.panel.measure(V, pw)[1], h - 24)
        if self.sheet:
            left, top = (w - pw) / 2, (h - ph) * .42
            self.origin = (w / 2, top + ph / 2)
            return self.panel.allocate(pw, ph, -1, Gsk.Transform.new().translate(Graphene.Point().init(left, top)))
        x, y, aw, ah = self.spot
        left = x if x + pw < w - 12 else x + aw - pw
        down = y + ah + 8 + ph < h - 12
        left, top = max(12, min(w - pw - 12, left)), max(12, min(h - ph - 12, y + ah + 8 if down else y - ph - 8))
        self.origin = (max(left, min(left + pw, x + aw / 2)), top if down else top + ph)
        self.panel.allocate(pw, ph, -1, Gsk.Transform.new().translate(Graphene.Point().init(left, top)))

    # ---- a cover flies from one page to the next
    def fly(self, texture, start, goal, radius, done):
        """goal is a widget that may not have its place yet."""
        if self.flight:
            self.flight["end"]()
        f = self.flight = {"texture": texture, "a": start, "goal": goal, "radius": radius, "p": 0, "anim": None}

        def end():
            if self.flight is f:
                self.flight = None
            goal.away = False
            goal.queue_draw()
            self.queue_draw()
            done()
        f["end"] = end
        goal.away = True

        def wait(_w, clock, first=[None]):
            first[0] = first[0] or clock.get_frame_time()
            if self.flight is not f:
                return False
            if goal.get_mapped() and goal.get_width() > 1 and not self.stage.pending:
                f["anim"] = spring(self, step, damping=.86, stiffness=190, done=end)
                return False
            if clock.get_frame_time() - first[0] > 400000:
                end()
                return False
            return True

        def step(v):
            f["p"] = v
            self.queue_draw()
        self.add_tick_callback(wait)
        self.queue_draw()

    def do_snapshot(self, s):
        f = self.flight
        if f:
            ok, r = f["goal"].compute_bounds(self)
            b = (r.origin.x, r.origin.y, r.size.width, r.size.height) if ok and r.size.width > 1 else f["a"]
            x, y, w, h = [i + (j - i) * f["p"] for i, j in zip(f["a"], b)]
            area, t = rect(x, y, w, h), f["texture"]
            shape, k = rounded(area, f["radius"]), max(w / t.get_width(), h / t.get_height())
            lift = math.sin(max(0, min(1, f["p"])) * math.pi)
            s.append_outset_shadow(shape, Gdk.RGBA(0, .03, .12, .5 * lift), 0, 14 * lift, 0, 34)
            s.push_rounded_clip(shape)
            s.append_scaled_texture(t, Gsk.ScalingFilter.TRILINEAR, rect(x + (w - t.get_width() * k) / 2, y + (h - t.get_height() * k) * .3, t.get_width() * k, t.get_height() * k))
            s.pop()
        if self.panel:
            if self.sheet:
                s.append_color(Gdk.RGBA(.02, .03, .06, .42 * max(0, min(1, self.p))), rect(0, 0, self.get_width(), self.get_height()))
            s.save()
            scaled(s, self.grown(), *getattr(self, "origin", (0, 0)))
            if self.shot:
                ok, r = self.panel.compute_bounds(self)
                s.push_opacity(max(0, min(1, self.p * 1.8)))
                s.append_texture(self.shot, r.inset_r(-60, -60))
                s.pop()
            elif self.p > .9:   # not before the way in has begun, that would be a flash
                self.snapshot_child(self.panel, s)
            s.restore()


def layer(w):
    return w.get_root().layer


def glide(view):
    """Mouse wheels move in steps: turn them into one soft movement."""
    state = {"goal": None, "last": 0}
    wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL, propagation_phase=Gtk.PropagationPhase.CAPTURE)

    def tick(_w, clock):
        a, now = view.get_vadjustment(), clock.get_frame_time()
        part = 1 - math.exp(-min(.05, (now - state["last"]) / 1e6) * 13)
        state["last"] = now
        state["goal"] = max(0, min(a.get_upper() - a.get_page_size(), state["goal"]))   # the page may have become shorter
        left = state["goal"] - a.get_value()
        a.set_value(state["goal"] if abs(left) < .6 else a.get_value() + left * part)
        if abs(left) < .6:
            state["goal"] = None
        return state["goal"] is not None

    def scroll(c, _dx, dy):
        if c.get_unit() != Gdk.ScrollUnit.WHEEL or not dy or c.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK:
            state["goal"] = None if c.get_unit() != Gdk.ScrollUnit.WHEEL else state["goal"]
            return False
        a, moving = view.get_vadjustment(), state["goal"] is not None
        state["goal"] = max(0, min(a.get_upper() - a.get_page_size(), (state["goal"] if moving else a.get_value()) + dy * 120))
        if not moving:
            state["last"] = view.get_frame_clock().get_frame_time()
            view.add_tick_callback(tick)
        return True
    wheel.connect("scroll", scroll)
    view.add_controller(wheel)
    return view


def appear(w, delay=0):
    """Pages after a rebuild do not need this; used for things that come up on their own."""
    w.set_opacity(0)
    GLib.timeout_add(delay, lambda: spring(w, lambda v: w.set_opacity(max(0, min(1, v)))) and False)


class Deck(Gtk.Overlay):
    """Real glass: what lies below a pane is cut out there and put back blurred. Everything next to it stays solid and sharp."""
    __gtype_name__ = "FinDeck"

    def __init__(self, child, panes):
        super().__init__(child=child)
        self.panes = panes   # () -> [((x, y, w, h), radius)]

    def bounds(self, w):
        if not w.get_mapped():
            return None
        ok, r = w.compute_bounds(self)
        return (r.origin.x, r.origin.y, r.size.width, r.size.height) if ok and r.size.width > 2 else None

    def do_snapshot(self, s):
        base = self.get_child()
        below = Gtk.Snapshot()
        self.snapshot_child(base, below)
        node = below.to_node()
        if node:
            full = node.get_bounds()
            panes = [(rect(*r), radius) for r, radius in self.panes() if r and rect(*r).intersection(full)[0]]
            if panes:
                s.push_mask(Gsk.MaskMode.INVERTED_ALPHA)
                for r, radius in panes:
                    s.push_rounded_clip(rounded(r, min(radius, r.size.height / 2)))
                    s.append_color(Gdk.RGBA(0, 0, 0, 1), r)
                    s.pop()
                s.pop()
            s.append_node(node)
            if panes:
                s.pop()
            for r, radius in panes:
                s.push_rounded_clip(rounded(r, min(radius, r.size.height / 2)))
                s.push_blur(22)
                s.push_clip(rect(r.origin.x - 60, r.origin.y - 60, r.size.width + 120, r.size.height + 120))
                s.append_node(node)
                s.pop()
                s.pop()
                s.pop()
        k = base.get_next_sibling()
        while k:
            self.snapshot_child(k, s)
            k = k.get_next_sibling()
