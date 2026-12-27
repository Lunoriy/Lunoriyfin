"""Accounts in the app: first start, sign in, profile, and the dashboard for administrators."""
import json
import os
import shutil
import subprocess
import threading
import time

from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk

from . import accounts, meta
from .library import DATA
from .motion import Segmented
from .parts import CENTER, FAR, H, START, TOP, V, Flow, box, button, clear, length, mark, menu_box, text

KEY = DATA / "signed-in"
ROLES = (("user", "User"), ("admin", "Administrator"))
KINDS = {"video": ("fin-film-symbolic", "Series and films", "series"), "music": ("fin-note-symbolic", "Music", "songs"), "books": ("fin-book-symbolic", "Books", "books")}


class Portrait(Gtk.Widget):
    """A profile picture or banner. Moving ones only move while they can be seen, frame by frame from one sheet."""
    __gtype_name__ = "FinPortrait"

    def __init__(self, person, w, h=None, still=False, **kw):
        super().__init__(**({"valign": CENTER} | kw))
        kind, self.w, self.h, self.at, self.timer = "banner" if h else "avatar", w, h or w, 0, 0
        self.round, self.first, self.sheet = (26 if h else w / 2), "" if h else person["name"][0].upper(), None
        self.hue = sum(ord(c) * 31 ** i for i, c in enumerate(person["name"])) % 360 / 360
        self.info = json.loads(person[kind] or "{}")
        self.moves = "sheet" in self.info and not still
        name = self.info.get("sheet" if self.moves else "still")
        if name:
            try:
                self.sheet = Gdk.Texture.new_from_filename(str(accounts.FACES / name))
            except GLib.Error:
                self.moves = False
        self.connect("map", lambda _w: self.run(True))
        self.connect("unmap", lambda _w: self.run(False))

    def run(self, on):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if on and self.moves:
            self.timer = GLib.timeout_add(1000 // self.info["fps"], self.next)

    def next(self):
        self.at = (self.at + 1) % self.info["frames"]
        self.queue_draw()
        return True

    def do_measure(self, way, _s):
        n = self.w if way == H else self.h
        return (min(n, 80) if way == H else n), n, -1, -1

    def do_snapshot(self, s):
        w, h = self.get_width(), self.get_height()
        area, frame = Graphene.Rect().init(0, 0, w, h), Gsk.RoundedRect()
        frame.init_from_rect(area, self.round)
        s.push_rounded_clip(frame)
        if self.sheet:
            t, i = self.sheet, self.info
            fw, fh = (i["w"], i["h"]) if self.moves else (t.get_width(), t.get_height())
            k = max(w / fw, h / fh)
            x, y = (self.at % i["cols"] * fw, self.at // i["cols"] * fh) if self.moves else (0, 0)
            s.append_scaled_texture(t, Gsk.ScalingFilter.TRILINEAR if not self.moves else Gsk.ScalingFilter.LINEAR,
                                    Graphene.Rect().init((w - fw * k) / 2 - x * k, (h - fh * k) / 2 - y * k, t.get_width() * k, t.get_height() * k))
        else:
            from .parts import hls, stop
            s.append_linear_gradient(area, Graphene.Point().init(0, 0), Graphene.Point().init(w, h), [stop(0, 1, hls(self.hue, .56)), stop(1, 1, hls(self.hue + .13, .32))])
            if self.first:
                line = self.create_pango_layout(self.first)
                d = line.get_context().get_font_description().copy()
                d.set_absolute_size(w * .44 * 1024)
                d.set_weight(700)
                line.set_font_description(d)
                tw, th = line.get_pixel_size()
                s.translate(Graphene.Point().init((w - tw) / 2, (h - th) / 2))
                s.append_layout(line, Gdk.RGBA(1, 1, 1, 1))
                s.translate(Graphene.Point().init(-(w - tw) / 2, -(h - th) / 2))
        s.pop()
        s.append_border(frame, [1] * 4, [Gdk.RGBA(1, 1, 1, .2)] * 4)


def field(label, value="", secret=False, act=None):
    e = Gtk.PasswordEntry(show_peek_icon=False) if secret else Gtk.Entry(max_length=200)
    e.set_text(value or "")
    e.add_css_class("field")
    e.update_property([Gtk.AccessibleProperty.LABEL], [label])
    if act:
        e.connect("activate", lambda _e: act())
    b = box(V, text(label, "dim", "small"), e, gap=5)
    b.entry = e
    return b


def switch(label, on, act=None, sub=None):
    s = Gtk.Switch(active=on, valign=CENTER)
    s.update_property([Gtk.AccessibleProperty.LABEL], [label])
    if act:
        s.connect("notify::active", lambda s, _p: act(s.get_active()))
    b = box(H, box(V, text(label), text(sub, "dim", "small", lines=3, max_width_chars=36) if sub else None, hexpand=True, valign=CENTER), s, gap=16)
    b.switch = s
    return b


def attempt(app, act):
    try:
        return act() or True
    except accounts.Refused as e:
        app.toast(str(e))
    return False


def dialog(app, name, kids, act=None, label="Save", width=420, extra=None):
    """A glass sheet in the middle of the window."""
    def go():
        if attempt(app, act):
            app.layer.popdown()
    line = box(H, extra, box(H, hexpand=True), button("Cancel", "chip", app.layer.popdown), button(label, "go small-go", go) if act else None, gap=9, margin_top=8)
    app.layer.open(None, box(V, text(name, "section"), *kids, line, gap=13, width_request=width, css=["sheet"]))
    first = next((k.entry for k in kids if hasattr(k, "entry")), None)
    if first:
        GLib.idle_add(lambda: first.grab_focus() and False)
    return go


def sure(app, words, act, label="Delete"):
    dialog(app, words, [], act, label)


# ---- the door
class Gate(Gtk.Box):
    """Before anything of the library can be seen."""

    def __init__(self, app):
        super().__init__(orientation=V)
        self.app, self.lib = app, app.lib
        self.append(Gtk.WindowHandle(child=box(H, box(H, hexpand=True), Gtk.WindowControls(side=Gtk.PackType.END, valign=CENTER), css=["headbar"])))
        self.body = box(V, gap=14, halign=CENTER, valign=CENTER, vexpand=True, margin_bottom=70)
        self.append(self.body)
        self.wrong = 0
        self.people() if accounts.users(self.lib) else self.setup()

    def setup(self):
        name, one, two = field("Your name", act=lambda: go()), field("Password, at least 6 characters", secret=True, act=lambda: go()), field("Password again", secret=True, act=lambda: go())
        net = switch("Use it in my network", False, sub="Phones, tablets and other computers at home can then sign in with a browser.")

        def go():
            if one.entry.get_text() != two.entry.get_text():
                return self.app.toast("The passwords are not the same")

            def make():
                id = accounts.create(self.lib, name.entry.get_text(), one.entry.get_text())
                if net.switch.get_active():
                    network(self.app, True)
                self.app.enter(accounts.user(self.lib, id), True)
            attempt(self.app, make)
        for k in (text("Welcome to Lunoriyfin", "big", xalign=.5), text("Create your account. It is the administrator and stays on this computer.", "dim", xalign=.5, margin_bottom=10), name, one, two, net, button("Create account", "go", go, halign=CENTER, margin_top=12)):
            self.body.append(k)
        for k in (name, one, two, net):
            k.set_size_request(360, -1)
            k.set_halign(CENTER)
        name.entry.connect("map", lambda e: GLib.idle_add(lambda: e.grab_focus() and False))
        self.fields = name.entry, one.entry, two.entry, go

    def people(self):
        clear(self.body)
        self.body.append(text("Who is watching?", "big", xalign=.5, margin_bottom=20))
        rows = box(V, gap=26)
        self.faces = []
        for u in accounts.users(self.lib):
            b = Gtk.Button(css_classes=["card"], child=box(V, Portrait(u, 112, halign=CENTER, css_classes=["art"]), text(u["name"], "name", xalign=.5), gap=11), halign=CENTER)
            b.connect("clicked", lambda _b, u=u: self.ask(u))
            self.faces.append(b)
            if len(self.faces) % 5 == 1:
                rows.append(box(H, gap=34, halign=CENTER))
            rows.get_last_child().append(b)
        self.body.append(rows)

    def ask(self, u):
        clear(self.body)
        self.word, self.stay = field("Password", secret=True, act=lambda: self.check(u)), switch("Stay signed in", True)
        for k in (Portrait(u, 112, halign=CENTER), text(u["name"], "big", xalign=.5), self.word, self.stay, box(H, button("Back", "chip", self.people), button("Sign in", "go", lambda: self.check(u)), gap=10, halign=CENTER, margin_top=8)):
            self.body.append(k)
        for k in (self.word, self.stay):
            k.set_size_request(300, -1)
            k.set_halign(CENTER)
        GLib.idle_add(lambda: self.word.entry.grab_focus() and False)

    def check(self, u):
        if not accounts.check(self.lib, u["name"], self.word.entry.get_text()):
            self.wrong += 1
            self.word.entry.set_text("")
            return self.app.toast("The password is wrong")
        self.app.enter(accounts.user(self.lib, u["id"]), self.stay.switch.get_active())


def remember(lib, id):
    KEY.touch(0o600)
    KEY.chmod(0o600)
    KEY.write_text(accounts.sign_in(lib, id, "App · this computer"))


def known(lib):
    return accounts.who(lib, KEY.read_text().strip()) if KEY.exists() else None


def forget(lib):
    if KEY.exists():
        accounts.sign_out(lib, KEY.read_text().strip())
        KEY.unlink()


# ---- the server is a small service of its own, so that others can watch while the app is closed
def service(*what):
    try:
        return subprocess.run(["systemctl", "--user", *what, "lunoriyfin.service"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def network(app, on, done=lambda: None):
    def work():
        service("enable" if on else "disable", "--now")
        state = service("is-active")
        GLib.idle_add(lambda: (state != "active" and on and app.toast("The server did not start"), done()) and False)
    threading.Thread(target=work, daemon=True).start()


# ---- profile
def choose_picture(app, id, kind, done):
    f = Gtk.FileFilter(name="Pictures and short videos")
    for m in ("image/png", "image/jpeg", "image/webp", "image/gif", "video/mp4", "video/webm"):
        f.add_mime_type(m)

    def chosen(d, r):
        try:
            path = d.open_finish(r).get_path()
        except GLib.Error:
            return
        use_picture(app, id, kind, path, done)
    Gtk.FileDialog(title="Choose a picture", default_filter=f).open(app.window, None, chosen)


def use_picture(app, id, kind, path, done):
    app.toast("Preparing the picture…")

    def work():
        try:
            accounts.picture(app.lib, id, kind, path)
            words = None
        except (accounts.Refused, OSError) as e:
            words = str(e) if isinstance(e, accounts.Refused) else "This file cannot be opened"
        GLib.idle_add(lambda: (app.toast(words) if words else done()) and False)
    threading.Thread(target=work, daemon=True).start()


def profile(app):
    lib, u, st = app.lib, app.me, app.lib.settings
    name, bio = field("Name", u["name"]), field("A few words about you", u["bio"])
    old, new, again = (field(x, secret=True) for x in ("Current password", "New password", "New password again"))

    def save():
        accounts.change(lib, u["id"], name=name.entry.get_text(), bio=bio.entry.get_text())
        app.me_again()
        app.toast("Saved")

    def password():
        if not accounts.check(lib, u["name"], old.entry.get_text()):
            raise accounts.Refused("The current password is wrong")
        if new.entry.get_text() != again.entry.get_text():
            raise accounts.Refused("The new passwords are not the same")
        accounts.change(lib, u["id"], password=new.entry.get_text())
        if KEY.exists():
            remember(lib, u["id"])
        for k in (old, new, again):
            k.entry.set_text("")
        app.toast("Password changed")

    def none():
        for k in accounts.SIZES:
            accounts.no_picture(lib, u["id"], k)
        app.me_again()
    banner = Gtk.Overlay(child=box(V, Portrait(u, 1200, 220, hexpand=True), box(V, height_request=74)), margin_start=18, margin_end=18, margin_top=TOP + 4)
    who = box(H, Portrait(u, 116), box(V, text(u["name"], "big"), text(u["bio"] or dict(ROLES)[u["role"]], "dim"), valign=FAR), gap=20, margin_start=26, valign=FAR, halign=START)
    banner.add_overlay(who)
    acts = box(H, button("Change picture", "chip", lambda: choose_picture(app, u["id"], "avatar", app.me_again)), button("Change banner", "chip", lambda: choose_picture(app, u["id"], "banner", app.me_again)),
               button("Remove pictures", "chip", none) if u["avatar"] or u["banner"] else None, text("PNG, JPG, WEBP, GIF, MP4 or WEBM", "dim", "small"), gap=9, margin_start=30)

    def panel(name, *kids):
        return box(V, text(name, "section"), *kids, gap=12, css=["glass", "panel"], hexpand=True, valign=START)
    panels = box(H, panel("About you", name, bio, button("Save", "chip", lambda: attempt(app, save), halign=START)), panel("Password", old, new, again, button("Change password", "chip", lambda: attempt(app, password), halign=START)),
                 panel("Playback", switch("Play the next episode by itself", st["autoplay"], lambda v: lib.save("autoplay", v)), switch("Skip openings and endings by itself", st["autoskip"], lambda v: lib.save("autoskip", v))),
                 gap=16, homogeneous=True, margin_start=30, margin_end=30)
    return Flow(box(V, banner, acts, panels, gap=20, margin_bottom=120))


# ---- dashboard
def size(n):
    return f"{n / 1e12:.1f} TB" if n > 1e12 else f"{n / 1e9:.0f} GB"


def ago(t):
    m = (time.time() - (t or 0)) / 60
    return "never" if not t else "now" if m < 5 else f"{m:.0f} min ago" if m < 60 else f"{m / 60:.0f} h ago" if m < 1440 else f"{m / 1440:.0f} days ago"


def admin(app):
    lib, people, libs = app.lib, accounts.overview(app.lib), accounts.libraries(app.lib)

    def files():
        app.scan()
        app.toast("Looking for new files")

    def refresh():
        meta.again(lib)
        app.scan()
        app.toast("Looking for covers and texts again")
    head = box(H, text("Dashboard", "big", hexpand=True), button("Look for new files", "chip", files), button("Refresh metadata", "chip", refresh), gap=10, margin_start=30, margin_end=30, margin_top=TOP + 10)
    counts = [(str(lib.one(f"select count(*) from {t}")[0]), n) for t, n in (("series", "Series"), ("episode", "Episodes"), ("song", "Songs"), ("epub", "Books"))]
    counts.append((size(shutil.disk_usage(DATA).free), "Free space"))
    facts = box(H, *[box(V, text(a, "figure", "num"), text(b, "dim", "small"), gap=1, css=["fact"]) for a, b in counts], css=["glass", "dash"], homogeneous=True, margin_start=30, margin_end=30)

    def part(name, label, act, rows):
        inner = box(V, css=["glass", "rows"])
        for r in rows:
            inner.append(r)
        return box(V, box(H, text(name, "section", hexpand=True), button(label, "chip", act) if label else None), inner, gap=10, margin_start=30, margin_end=30)

    def row(front, name, sub, tag, strong, act):
        b = Gtk.Button(css_classes=["line"], child=box(H, front, box(V, text(name, "name"), text(sub, "dim", "small"), hexpand=True, valign=CENTER), text(tag, "role", "strong" if strong else "", valign=CENTER) if tag else None, gap=14))
        b.connect("clicked", lambda _b: act())
        return b
    users = [row(Portrait(u, 44, still=True), u["name"], f"Watching {u['watching']}" if u["watching"] else f"Last here {ago(u['seen'])} · {length(u['secs']) or '0 min'} watched", dict(ROLES)[u["role"]], u["role"] == "admin", lambda u=u: edit_user(app, u, libs)) for u in people]
    shelves = [row(Gtk.Image(icon_name=KINDS[l["kind"]][0], pixel_size=20, margin_start=10, margin_end=10), l["name"], f"{l['count']} {KINDS[l['kind']][2]} · {l['path']}" if l["there"] else f"Folder not found · {l['path']}",
                   "Everyone" if l["everyone"] else f"{len(l['users'])} people" if l["users"] else "Administrators", False, lambda l=l: edit_library(app, l, people)) for l in libs]
    net = text("Checking…", "dim", "small", selectable=True)
    line = box(H, Gtk.Image(icon_name="fin-home-symbolic", pixel_size=20, margin_start=10, margin_end=10), box(V, text("Use it in my network", "name"), net, hexpand=True, valign=CENTER), gap=14, css=["fact"])
    share = Gtk.Switch(valign=CENTER, sensitive=False)
    code = button("Phone app", "chip", lambda: phone(app, code.where), visible=False, margin_end=6)
    code.where = ""
    line.append(code)
    line.append(share)
    app.code = code

    def state():
        def work():
            on = service("is-active") == "active"
            from .server import reach
            where, number = reach(lib.common["port"])

            def show():
                if not share.get_root():
                    return False
                share.busy = True
                share.set_active(on)
                share.busy = False
                share.set_sensitive(True)
                code.set_visible(on)
                code.where = where
                net.set_label(f"{where}" + (f"  or  {number}" if number != where else "") if on else "Off. Only this computer can use Lunoriyfin.")
                return False
            GLib.idle_add(show)
        threading.Thread(target=work, daemon=True).start()
    share.busy = False

    def flip(s, _p):
        if not s.busy:
            s.set_sensitive(False)
            net.set_label("One moment…")
            network(app, s.get_active(), lambda: GLib.timeout_add(500, lambda: state() and False))
    share.connect("notify::active", flip)
    share.connect("map", lambda _s: state())
    app.share = share
    online = box(H, Gtk.Image(icon_name="fin-find-symbolic", pixel_size=20, margin_start=10, margin_end=10), box(H, switch("Find covers and texts online", lib.common["online"], lambda v: lib.save("online", v), "Only the names of series and songs are sent."), hexpand=True), gap=14, css=["fact"])
    online.get_last_child().get_first_child().set_hexpand(True)
    return Flow(box(V, head, facts, part("People", "Add person", lambda: edit_user(app, None, libs), users), part("Libraries", "Add library", lambda: edit_library(app, None, people), shelves), part("Server", None, None, [line, online]), gap=24, margin_bottom=120))


def phone(app, where):
    """The camera of the phone opens the address, no typing."""
    try:
        png = subprocess.run(["qrencode", "-t", "PNG", "-s", "9", "-m", "3", "-o", "-", where], capture_output=True, timeout=5).stdout
        picture = Gtk.Picture(paintable=Gdk.Texture.new_from_bytes(GLib.Bytes.new(png)), width_request=230, height_request=230, halign=CENTER, css_classes=["code"], overflow=Gtk.Overflow.HIDDEN)
    except (OSError, subprocess.TimeoutExpired, GLib.Error):
        picture = None
    steps = "1.  Be in the same Wi-Fi and scan this with the camera.\n2.  In Safari tap Share, then “Add to Home Screen”.\n3.  Open Lunoriyfin from the Home Screen and sign in."
    dialog(app, "Lunoriyfin on your phone", [picture, text(where, "name", xalign=.5, selectable=True), text(steps, "dim", lines=8)], width=360)


def choice(items, chosen):
    s = Segmented(items, lambda k: s.pick(k), chosen)
    s.set_halign(START)
    return s


def edit_user(app, u, libs):
    lib, hidden = app.lib, [l for l in libs if not l["everyone"]]
    name, word, role = field("Name", u["name"] if u else ""), field("New password (empty: it stays)" if u else "Password, at least 6 characters", secret=True), choice(ROLES, u["role"] if u else "user")
    may = [(l["id"], switch(l["name"], bool(u) and u["id"] in l["users"])) for l in hidden]

    def save():
        if u:
            if u["id"] == app.me["id"] and role.chosen != "admin":
                raise accounts.Refused("You cannot take the role away from yourself")
            accounts.change(lib, u["id"], name.entry.get_text(), word.entry.get_text() or None, role.chosen)
            id = u["id"]
        else:
            id = accounts.create(lib, name.entry.get_text(), word.entry.get_text(), role.chosen)
        lib.run("delete from library_user where user=?", id)
        for l, s in may:
            if s.switch.get_active():
                lib.run("insert into library_user values(?,?)", l, id)
        if u and u["id"] == app.me["id"] and word.entry.get_text() and KEY.exists():
            remember(lib, id)
        app.me_again()

    def gone():
        accounts.remove(lib, u["id"])
        app.redraw()
    extra = button("Delete", "chip bad", lambda: sure(app, f"Delete {u['name']} with everything they watched?", gone)) if u and u["id"] != app.me["id"] else None
    dialog(app, u["name"] if u else "Add person", [name, word, box(V, text("Role", "dim", "small"), role, gap=5), text("May also see", "dim", "small") if may else None, *[s for _l, s in may]], save, extra=extra)


def edit_library(app, l, people):
    lib = app.lib
    name, path = field("Name", l["name"] if l else ""), field("Folder", l["path"] if l else "")
    kind = choice([(k, v[1]) for k, v in KINDS.items()], l["kind"] if l else "video")
    who = box(V, text("Who may see it (administrators always)", "dim", "small"), gap=9)
    may = [(u["id"], switch(u["name"], bool(l) and u["id"] in l["users"])) for u in people if u["role"] != "admin"]
    for _id, s in may:
        who.append(s)
    all_ = switch("Everyone may see it", not l or bool(l["everyone"]), lambda v: who.set_visible(not v and bool(may)))
    who.set_visible(bool(l) and not l["everyone"] and bool(may))
    path.entry.set_hexpand(True)
    path.remove(path.entry)

    def pick():
        def chosen(d, r):
            try:
                path.entry.set_text(d.select_folder_finish(r).get_path())
            except GLib.Error:
                pass
        at = path.entry.get_text()
        Gtk.FileDialog(title="Choose a folder", initial_folder=Gio.File.new_for_path(at if os.path.isdir(at) else "/srv")).select_folder(app.window, None, chosen)
    path.append(box(H, path.entry, button("Choose…", "chip", pick), gap=8))

    def save():
        accounts.save_library(lib, l and l["id"], name.entry.get_text(), kind.chosen, path.entry.get_text(), all_.switch.get_active(), [i for i, s in may if s.switch.get_active()])
        app.redraw()
        app.scan()

    def gone():
        accounts.remove_library(lib, l["id"])
        app.redraw()
    extra = button("Remove", "chip bad", lambda: sure(app, f"Remove “{l['name']}”? The files stay where they are.", gone, "Remove")) if l else None
    dialog(app, l["name"] if l else "Add library", [name, None if l else box(V, text("What is inside", "dim", "small"), kind, gap=5), path, all_, who], save, width=500, extra=extra)


# ---- playlists
def name_playlist(app, tracks=(), p=None):
    f = field("Name", p["name"] if p else "")

    def save():
        if not f.entry.get_text().strip():
            raise accounts.Refused("Please give the playlist a name")
        if p:
            app.lib.change_playlist(p["id"], name=f.entry.get_text())
            app.redraw()
        else:
            id = app.lib.new_playlist(f.entry.get_text(), tracks)
            app.stamp += 1
            app.go(("list", id))
    go = dialog(app, "Rename playlist" if p else "New playlist", [f], save, "Save" if p else "Create", 340)
    f.entry.connect("activate", lambda _e: go())
    app.asked = f.entry, go


def playlist_items(app, t, inside=None):
    """What can be done with a song."""
    lib = app.lib

    def add(p):
        lib.add_to_playlist(p["id"], [t["id"]])
        app.stamp += 1
        app.toast(f"Added to {p['name']}")

    def take():
        lib.take_from_playlist(inside, t["id"])
        app.redraw()
    return [(f"Add to {p['name']}", lambda p=p: add(p)) for p in lib.playlists() if p["mine"] and p["id"] != inside] + [("New playlist…", lambda: name_playlist(app, [t["id"]]))] + ([("Remove from playlist", take)] if inside and lib.owns(inside) else [])
