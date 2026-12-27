"""Small building blocks: pictures, cards, rows."""
import colorsys
import zlib
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gdk, GdkPixbuf, GLib, GObject, Graphene, Gsk, Gtk, Pango

from .library import ART
from .motion import Glyph, calm, glide, layer, spring

TOP = 62   # height of the bar that floats above every page

V, H = Gtk.Orientation.VERTICAL, Gtk.Orientation.HORIZONTAL
START, CENTER, FAR, FILL = Gtk.Align.START, Gtk.Align.CENTER, Gtk.Align.END, Gtk.Align.FILL
WHITE = Gdk.RGBA(1, 1, 1, 1)


def box(way, *kids, gap=0, css=(), **kw):
    b = Gtk.Box(orientation=way, spacing=gap, css_classes=list(css), **kw)
    for k in kids:
        if k:
            b.append(k)
    return b


def text(s="", *css, lines=1, **kw):
    return Gtk.Label(label=s, css_classes=list(css), **({"xalign": 0, "ellipsize": Pango.EllipsizeMode.END, "lines": lines, "wrap": lines != 1, "wrap_mode": Pango.WrapMode.WORD_CHAR} | kw))


def button(label, css, act, icon=None, tip=None, **kw):
    child = Glyph(icon, 24 if "main" in css else 19) if icon and not label else box(H, Glyph(icon, 16), Gtk.Label(label=label), gap=8, halign=CENTER) if icon else Gtk.Label(label=label)
    b = Gtk.Button(child=child, css_classes=css.split(), **({"valign": CENTER} | kw))
    if tip:
        b.set_tooltip_text(tip)
        b.update_property([Gtk.AccessibleProperty.LABEL], [tip])
    b.connect("clicked", lambda _b: act())
    return b


def mark(w, css, on):
    (w.add_css_class if on else w.remove_css_class)(css)


def clear(b):
    while k := b.get_first_child():
        b.remove(k)


def clock(s):
    s = max(0, int(s or 0))
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


def length(s):
    m = round((s or 0) / 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min" if m else ""


def place(ep):
    return f"Special {ep['num']}" if ep["season"] == 0 else f"S{ep['season']} E{ep['num']}"


def title(ep):
    return ep["title"] or (f"Special {ep['num']}" if ep["season"] == 0 else f"Episode {ep['num']}")


class Pictures:
    """Decodes in the background, in the size that is needed, and forgets what was not shown for a while."""

    def __init__(self, keep=140):
        self.pool, self.kept, self.keep = ThreadPoolExecutor(3), OrderedDict(), keep

    def get(self, name, height, done):
        key = (name, height)
        if key in self.kept:
            self.kept.move_to_end(key)
            return self.kept[key]

        def work():
            try:
                _f, _w, full = GdkPixbuf.Pixbuf.get_file_info(str(ART / name))
                p = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ART / name), -1, min(height, full), True)
                t = Gdk.MemoryTexture.new(p.get_width(), p.get_height(), Gdk.MemoryFormat.R8G8B8A8 if p.get_has_alpha() else Gdk.MemoryFormat.R8G8B8, p.read_pixel_bytes(), p.get_rowstride())
            except GLib.Error:
                t = None
            GLib.idle_add(lambda: calm.later(lambda: arrive(t)) and False)

        def arrive(t):
            self.kept[key] = t
            while len(self.kept) > self.keep:
                self.kept.popitem(last=False)
            done(t)
            return False
        self.pool.submit(work)
        return None


pictures = Pictures()


class Art(Gtk.Widget):
    """A picture that fills its rounded frame, fades in and can carry a thin progress line."""
    __gtype_name__ = "FinArt"

    def __init__(self, w, h, name=None, radius=18, part=0, fade=False, tone=None, icon="fin-film-symbolic", **kw):
        super().__init__(css_classes=["art"], **kw)
        self.w, self.h, self.radius, self.part, self.fade, self.texture, self.name, self.shown, self.away = w, h, radius, part, fade, None, None, 0, False
        self.icon, self.tone = icon, None
        self.anim = Adw.TimedAnimation.new(self, 0, 1, 420, Adw.CallbackAnimationTarget.new(self.step))
        self.anim.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        self.set(name, tone)

    def step(self, v):
        self.shown = v
        self.queue_draw()

    def set(self, name, tone=None):
        self.tone = zlib.crc32(tone.encode()) % 100 / 100 if tone and not name else None
        if name == self.name and self.texture:
            return
        self.name, self.texture, self.shown = name, None, 1
        if name:
            factor = self.get_scale_factor()
            self.texture = pictures.get(name, int(1080 if self.fade else self.h * 1.15 * factor), lambda t: name == self.name and self.arrive(t))
        self.queue_draw()

    def arrive(self, t):
        self.texture = t
        self.anim.play()

    def do_measure(self, way, _for):
        size = self.w if way == H else self.h
        return (min(size, 60) if self.fade and way == H else size), size, -1, -1

    def do_snapshot(self, s):
        w, h = self.get_width(), self.get_height()
        area = Graphene.Rect().init(0, 0, w, h)
        if self.away:
            return
        frame = Gsk.RoundedRect()
        frame.init_from_rect(area, self.radius)
        s.push_rounded_clip(frame)
        if not self.texture or self.shown < 1:
            c = Gdk.RGBA(.13, .16, .24, 1) if self.name else Gdk.RGBA(1, 1, 1, .09)   # pictures are never see-through, not even while they appear
            s.append_color(c, area)
            if not self.texture and not self.fade and not self.name:
                if self.tone is not None:   # a song without any cover gets its own colours
                    a, b = (hls(self.tone + d, l) for d, l in ((0, .56), (.13, .30)))
                    s.append_linear_gradient(area, Graphene.Point().init(0, 0), Graphene.Point().init(w, h), [stop(0, 1, a), stop(1, 1, b)])
                size = min(w, h) * .32
                icon = Gtk.IconTheme.get_for_display(self.get_display()).lookup_icon(self.icon, None, int(size), 1, Gtk.TextDirection.NONE, Gtk.IconLookupFlags.FORCE_SYMBOLIC)
                s.save()
                s.translate(Graphene.Point().init((w - size) / 2, (h - size) / 2))
                icon.snapshot_symbolic(s, size, size, [Gdk.RGBA(1, 1, 1, .45 if self.tone is None else .92)])
                s.restore()
        if self.texture:
            tw, th = self.texture.get_width(), self.texture.get_height()
            k = max(w / tw, h / th)
            s.push_opacity(self.shown)
            s.append_scaled_texture(self.texture, Gsk.ScalingFilter.TRILINEAR, Graphene.Rect().init((w - tw * k) / 2, (h - th * k) * (.3 if self.fade or h > w else .5), tw * k, th * k))
            s.pop()
        if self.fade:   # room for words: the picture itself gets darker at the bottom, it stays solid
            s.append_linear_gradient(area, Graphene.Point().init(0, h * .3), Graphene.Point().init(0, h), [stop(0, 0, 0), stop(1, .78, 0)])
        if self.part > 0:
            s.append_linear_gradient(Graphene.Rect().init(0, h - 40, w, 40), Graphene.Point().init(0, h - 40), Graphene.Point().init(0, h), [stop(0, 0, 0), stop(1, .6, 0)])
            for width, alpha in ((w - 20, .35), ((w - 20) * min(1, self.part), 1)):
                line = Gsk.RoundedRect()
                line.init_from_rect(Graphene.Rect().init(10, h - 12, max(4, width), 4), 2)
                s.push_rounded_clip(line)
                s.append_color(Gdk.RGBA(1, 1, 1, alpha), Graphene.Rect().init(10, h - 12, max(4, width), 4))
                s.pop()
        s.pop()
        s.append_border(frame, [1] * 4, [Gdk.RGBA(1, 1, 1, .16)] * 4)
        s.append_inset_shadow(frame, Gdk.RGBA(1, 1, 1, .34), 0, 1, 0, 1)


def hls(h, l):
    return colorsys.hls_to_rgb(h % 1, l, .5)


def stop(at, alpha, white=1):
    c = Gsk.ColorStop()
    c.offset, c.color = at, Gdk.RGBA(*(white if isinstance(white, tuple) else (white,) * 3), alpha)
    return c


class Flow(Gtk.ScrolledWindow):
    """Vertical page that runs on below the glass of the top bar."""
    __gtype_name__ = "FinFlow"

    def __init__(self, child):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=child)
        glide(self)


class Shelf(Gtk.Box):
    """A row of cards that scrolls sideways."""

    def __init__(self, name, cards):
        super().__init__(orientation=V, spacing=4)
        self.append(text(name, "section", margin_start=30))
        self.row = box(H, *cards, gap=18, margin_start=30, margin_end=30, margin_top=10, margin_bottom=8)
        self.view = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.EXTERNAL, child=self.row)
        side = [button("", "round", lambda d=d: self.turn(d), icon, tip) for d, icon, tip in ((-1, "fin-left-symbolic", "Back"), (1, "fin-right-symbolic", "Forward"))]
        head = self.get_first_child()
        self.remove(head)
        head.set_hexpand(True)
        self.arrows = box(H, *side, margin_end=26)
        self.arrows.add_css_class("arrows")
        self.add_css_class("shelf")
        self.append(box(H, head, self.arrows))
        self.append(self.view)
        a = self.view.get_hadjustment()
        a.connect("changed", lambda a: self.arrows.set_visible(a.get_upper() > a.get_page_size() + 2))
        self.anim = None

    def turn(self, way):
        a = self.view.get_hadjustment()
        self.anim = spring(self, a.set_value, a.get_value(), max(0, min(a.get_upper() - a.get_page_size(), a.get_value() + way * a.get_page_size() * .8)), stiffness=120)


def card(art, name, sub, act, badge=None, menu=None, lines=1):
    over = Gtk.Overlay(child=art)
    if badge == "done":
        over.add_overlay(box(H, Gtk.Image(icon_name="fin-check-symbolic", pixel_size=14), css=["badge", "done"], halign=FAR, valign=START))
    elif badge:
        over.add_overlay(text(str(badge), "badge", "num", halign=FAR, valign=START))
    b = Gtk.Button(css_classes=["card"], valign=START, halign=CENTER, tooltip_text=name,
                   child=box(V, over, text(name, "name", lines=lines, margin_top=9, width_request=art.w, max_width_chars=1), sub is not None and text(sub, "dim", "small", max_width_chars=1), gap=1))
    b.connect("clicked", lambda _b: act())
    if menu:
        right_click(b, menu)
    return b


def right_click(w, items):
    """items() gives (label, action) pairs when the menu opens."""
    click = Gtk.GestureClick(button=3)
    click.connect("pressed", lambda _g, _n, x, y: layer(w).open(w, menu_box(items(), layer(w)), (x, y)))
    w.add_controller(click)


def menu_box(items, pop):
    b = box(V, gap=1)
    for label, act, *on in items:
        line = box(H, text(label, hexpand=True), Gtk.Image(icon_name="fin-check-symbolic", pixel_size=15, opacity=1 if on[0] else 0) if on else None, gap=22)
        k = Gtk.Button(child=line, css_classes=["line"])
        k.connect("clicked", lambda _b, act=act: (pop.popdown(), act()))
        b.append(k)
    return b


def long_menu(inner, height=400, width=-1):
    return glide(Gtk.ScrolledWindow(child=inner, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, propagate_natural_width=True, max_content_height=height, width_request=width))


class Slider(Gtk.Scale):
    """Time line: tells its owner only about changes made by hand."""

    def __init__(self, moved, **kw):
        super().__init__(orientation=H, draw_value=False, adjustment=Gtk.Adjustment(lower=0, upper=1, step_increment=5, page_increment=30), **({"hexpand": True, "valign": CENTER} | kw))
        self.touched = 0
        self.connect("change-value", self.by_hand, moved)

    def by_hand(self, _s, _k, value, moved):
        a = self.get_adjustment()
        value = max(a.get_lower(), min(a.get_upper(), value))
        self.touched = GLib.get_monotonic_time()
        self.set_value(value)
        moved(value)
        return True

    def show_at(self, value, upper):
        if GLib.get_monotonic_time() - self.touched > 400000:
            if upper and abs(self.get_adjustment().get_upper() - upper) > .5:
                self.set_range(0, upper)
            self.set_value(value or 0)


class Item(GObject.Object):
    __gtype_name__ = "FinItem"

    def __init__(self, data):
        super().__init__()
        self.data = data
