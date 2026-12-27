"""Lunoriyfin for the network: every phone, tablet and computer with a browser. Only the standard library, no window, no GTK."""
import datetime
import json
import mimetypes
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from posixpath import normpath
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import accounts, intro, meta
from .library import ART, DATA, PERSONAL, Epub, Library

WEB = Path(__file__).with_name("web")
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "lunoriyfin" / "stream"
ROOM = 6 * 2 ** 30   # for films in a form that browsers understand
POLICY = "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; frame-ancestors 'self'; base-uri 'none'; form-action 'self'"
BOOK_POLICY = "default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self'; sandbox allow-same-origin"
LOOK = """<style>html{background:transparent}body{background:transparent!important;color:rgba(255,255,255,.93)!important;font:19px/1.72 'Adwaita Sans',Inter,-apple-system,'Segoe UI',sans-serif!important;max-width:42em;margin:0 auto!important;
padding:26px 22px 120px!important}body *{background:transparent!important;color:inherit!important;font-family:inherit!important;line-height:inherit!important}img,svg,image{max-width:100%!important;max-height:92vh!important;height:auto;border-radius:14px;display:block;margin:12px auto}
a{color:#99cbff!important}</style>"""


def rows(found):
    return [dict(r) for r in found]


def slim(r, *drop):
    return {k: r[k] for k in r.keys() if k not in ("path", "mtime", "size", "probed", "marked", "pass", *drop)}


class Busy:
    """One door per name, so that the same film is never prepared twice at once."""

    def __init__(self):
        self.lock, self.doors = threading.Lock(), {}

    def door(self, name):
        with self.lock:
            return self.doors.setdefault(name, threading.Lock())


busy, tries = Busy(), {}


def ready_film(ep):
    """Browsers want MP4 with AAC. Only the box around the picture is changed, which takes a second or two; nothing is computed anew."""
    if ep["path"].lower().endswith((".mp4", ".m4v", ".webm")):
        return ep["path"]
    CACHE.mkdir(parents=True, exist_ok=True)
    out = CACHE / f"{ep['id']}-{int(ep['mtime'])}.mp4"
    with busy.door(out.name):
        if not out.exists():
            old = sorted(CACHE.glob("*.mp4"), key=lambda f: f.stat().st_atime)
            total = sum(f.stat().st_size for f in old)
            while old and (total + ep["size"] > ROOM or shutil.disk_usage(CACHE).free < ep["size"] * 2 + 5 * 2 ** 30):
                total -= old[0].stat().st_size
                old.pop(0).unlink(missing_ok=True)
            streams = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", ep["path"]], capture_output=True, timeout=30).stdout or b"{}").get("streams", [])
            sound = "copy" if all(s["codec_name"] in ("aac", "mp3") for s in streams if s["codec_type"] == "audio") else "aac"
            hevc = ["-tag:v", "hvc1"] if any(s.get("codec_name") == "hevc" for s in streams) else []
            part = out.with_suffix(".part")
            done = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", ep["path"], "-map", "0:v:0", "-map", "0:a?", "-c:v", "copy", *hevc, "-c:a", sound, "-movflags", "+faststart", "-f", "mp4", str(part)], capture_output=True)
            if done.returncode:
                part.unlink(missing_ok=True)
                raise accounts.Refused("This film cannot be prepared for the browser")
            part.rename(out)
    os.utime(out)
    return str(out)


class Handler(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version = "HTTP/1.1", "Lunoriyfin", ""
    timeout = 60
    lib = None

    def log_message(self, *_a):
        pass

    # ---- answers
    def send(self, code, body=b"", kind="application/json", **head):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        head = {"Content-Type": kind, "Content-Length": str(len(body)), "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "Content-Security-Policy": POLICY, "Cache-Control": "no-store"} | {k.replace("_", "-"): v for k, v in head.items()}
        for k, v in head.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def file(self, path, kind=None, keep="private, max-age=604800"):
        """A file or the part of it that was asked for."""
        try:
            f = open(path, "rb")
        except OSError:
            return self.send(404, {"error": "Not found"})
        with f:
            size = os.fstat(f.fileno()).st_size
            begin, end = 0, size - 1
            asked = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if asked and any(asked.groups()):
                if asked[1]:
                    begin, end = int(asked[1]), min(end, int(asked[2] or end))
                else:
                    begin = max(0, size - int(asked[2]))
                if begin > end:
                    return self.send(416, b"", Content_Range=f"bytes */{size}")
            self.send_response(206 if asked else 200)
            for k, v in {"Content-Type": kind or mimetypes.guess_type(str(path))[0] or "application/octet-stream", "Content-Length": str(end - begin + 1), "Accept-Ranges": "bytes", "Cache-Control": keep,
                         "X-Content-Type-Options": "nosniff"}.items():
                self.send_header(k, v)
            if asked:
                self.send_header("Content-Range", f"bytes {begin}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            self.wfile.flush()
            try:
                self.connection.settimeout(300)
                self.connection.sendfile(f, begin, end - begin + 1)
            except (OSError, socket.timeout):
                self.close_connection = True

    # ---- questions
    def handle_any(self):
        self.me, self.took = None, False
        self.lib.act(None)   # nobody sees anything until it is clear who is asking
        url = urlparse(self.path)
        self.ask = {k: v[0] for k, v in parse_qs(url.query).items()}
        parts = [unquote(p) for p in url.path.split("/") if p]
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            self.token = cookie["lunoriyfin"].value if "lunoriyfin" in cookie else ""
            self.me = accounts.who(self.lib, self.token)
            if self.me:
                self.lib.act(self.me["id"], self.me["role"])
            if self.command in ("POST", "PUT") and self.headers.get("X-Lunoriyfin") != "1":   # other websites cannot send this
                return self.refuse(403, "Not allowed")
            self.route(parts)
        except accounts.Refused as e:
            self.refuse(400, str(e))
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except (KeyError, ValueError, TypeError, IndexError):
            self.refuse(400, "This request makes no sense")
        except Exception:  # noqa: BLE001  one broken request must not stop the server
            import traceback
            traceback.print_exc()
            self.refuse(500, "Something went wrong")

    do_GET = do_HEAD = do_POST = do_PUT = handle_any

    def refuse(self, code, words):
        if int(self.headers.get("Content-Length") or 0) and not self.took:
            self.close_connection = True
        self.send(code, {"error": words})

    def body(self, limit=200_000):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise accounts.Refused("The file is too large")
        self.took = True
        return self.rfile.read(n)

    def said(self):
        got = json.loads(self.body() or b"{}")
        if not isinstance(got, dict):
            raise ValueError
        return got

    def route(self, p):
        if not p or p[0] not in ("api", "art", "face", "film", "song", "book"):
            if len(p) == 1 and re.fullmatch(r"apple-touch-icon[\w-]*\.png", p[0]):   # iOS also tries names with sizes
                p = ["apple-touch-icon.png"]
            name = p[0] if len(p) == 1 and (WEB / p[0]).is_file() and re.fullmatch(r"[\w.-]+", p[0]) else "index.html"
            if self.command not in ("GET", "HEAD") or len(p) > 1 or p and name == "index.html" and "." in p[0] and p[0] != name:
                return self.refuse(404, "Not found")
            return self.send(200, (WEB / name).read_bytes(), {"js": "text/javascript", "css": "text/css", "svg": "image/svg+xml", "png": "image/png", "ico": "image/x-icon", "json": "application/manifest+json"}.get(name.rsplit(".", 1)[-1], "text/html; charset=utf-8"), Cache_Control="no-cache")
        if p[0] == "api" and p[1:] and (self.command, p[1]) in (("GET", "state"), ("POST", "login"), ("POST", "logout")):
            return getattr(self, "open_" + p[1])()
        if p[0] == "face" and len(p) == 2 and re.fullmatch(r"(avatar|banner)-[\w-]+\.(jpg|mp4)", p[1]) and (self.me or p[1].startswith("avatar")):
            return self.file(accounts.FACES / p[1])
        if p[0] == "face":
            return self.refuse(404, "Not found")
        if not self.me:
            return self.refuse(401, "Please sign in")
        if p[0] != "api":
            return self.command in ("GET", "HEAD") and getattr(self, "give_" + p[0])(*p[1:])
        if len(p) > 1 and p[1] == "admin":
            if self.me["role"] != "admin":
                return self.refuse(403, "Only for administrators")
            act = getattr(self, f"admin_{self.command.lower()}_{p[2] if len(p) > 2 else 'all'}", None)
            return act(*p[3:]) if act else self.refuse(404, "Not found")
        act = getattr(self, f"{self.command.lower()}_{p[1]}", None) if len(p) > 1 and p[1].isalpha() else None
        return act(*p[2:]) if act else self.refuse(404, "Not found")

    # ---- signing in
    def person(self, u):
        return {"id": u["id"], "name": u["name"], "role": u["role"], "bio": u["bio"], "avatar": json.loads(u["avatar"] or "null"), "banner": json.loads(u["banner"] or "null")}

    def open_state(self):
        self.send(200, {"name": self.lib.common["name"], "me": self.me and self.person(self.me) | {"wishes": {k: v for k, v in self.lib.wishes().items() if k in PERSONAL}},
                        "people": [] if self.me else [{"name": u["name"], "avatar": json.loads(u["avatar"] or "null")} for u in accounts.users(self.lib)]})

    def open_login(self):
        said, now = self.said(), time.time()
        keys = (self.client_address[0], str(said.get("name", "")).strip().lower()[:40])
        for k in keys:
            tries[k] = [t for t in tries.get(k, []) if now - t < 300]
        if len(tries[keys[0]]) >= 20 or len(tries[keys[1]]) >= 8:
            return self.refuse(429, "Too many attempts. Please wait five minutes.")
        u = accounts.check(self.lib, str(said.get("name", "")), str(said.get("password", "")))
        if not u:
            for k in keys:
                tries[k].append(now)
            return self.refuse(401, "Name or password is wrong")
        tries.pop(keys[1], None)
        token = accounts.sign_in(self.lib, u["id"], self.device())
        self.send(200, {"ok": True}, Set_Cookie=f"lunoriyfin={token}; HttpOnly; SameSite=Strict; Path=/" + ("; Max-Age=5184000" if said.get("stay") else ""))

    def device(self):
        a = self.headers.get("User-Agent", "")
        system = next((n for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux")) if k in a), "Device")
        return f"{next((n for n in ('Firefox', 'Edg', 'OPR', 'Chrome', 'Safari') if n in a), 'Browser').replace('Edg', 'Edge').replace('OPR', 'Opera')} · {system}"

    def open_logout(self):
        self.body()
        accounts.sign_out(self.lib, self.token)
        self.send(200, {"ok": True}, Set_Cookie="lunoriyfin=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/")

    # ---- library
    def get_home(self):
        new = self.lib.shows("new")
        today = datetime.date.today()
        days = {(r["day"], r["kind"]): r["secs"] for r in self.lib.rows("select * from day where day>=?", (today - datetime.timedelta(days=6)).isoformat())}
        week = [[(today - datetime.timedelta(days=6 - i)).weekday(), days.get(((today - datetime.timedelta(days=6 - i)).isoformat(), "video"), 0)] for i in range(7)]
        n, seen = self.lib.one("select count(*), coalesce(sum(seen),0) from ep")
        wide = [s for s in new if "-wide" in (s["backdrop"] or "")] or new
        hero = random.Random(int(time.time() // 86400)).choice(wide) if wide else None
        self.send(200, {"going": [{"show": slim(s, "about"), "ep": slim(e)} for s, e in self.lib.going_on()], "hero": hero and slim(hero), "heroEp": hero and slim(self.lib.next_episode(hero["id"]) or self.lib.episodes(hero["id"])[0]),
                        "new": [slim(s, "about") for s in new[:20]], "favs": [slim(s, "about") for s in new if s["fav"]], "week": week, "episodes": n, "seen": seen, "books": [slim(b) for b in self.lib.rows("select * from book where last>0 and part<.99 order by last desc limit 10")]})

    def get_shows(self):
        sort = self.ask.get("sort", "name")
        self.send(200, {"shows": [slim(s, "about") for s in self.lib.shows(sort if sort in ("name", "new", "score", "year") else "name", self.ask.get("genre") or None)], "genres": self.lib.genres()})

    def get_show(self, id):
        s = self.lib.show(int(id))
        if not s or not s["name"]:
            return self.refuse(404, "Not found")
        e = self.lib.next_episode(int(id))
        self.send(200, {"show": slim(s), "episodes": [slim(e) for e in self.lib.episodes(int(id))], "next": e and e["id"]})

    def get_search(self):
        shows, eps, tracks, books = self.lib.search(self.ask.get("q", "")[:80])
        self.send(200, {"shows": [slim(s, "about") for s in shows], "eps": [slim(e) for e in eps], "tracks": [slim(t) for t in tracks], "books": [slim(b) for b in books]})

    def episode(self, id):
        e = self.lib.one("select * from ep where id=?", int(id))
        if not e:
            raise accounts.Refused("This episode is not there")
        return e

    def get_ep(self, id):
        """Everything the player needs. The next episode gets prepared, so that it starts at once."""
        e = self.episode(id)
        after, before = self.lib.after(e), self.lib.before(e)
        self.send(200, {"ep": slim(e), "show": slim(self.lib.show(e["show"]), "about"), "after": after and slim(after), "before": before and before["id"]})
        if not e["marked"]:
            threading.Thread(target=self.learn, args=(e,), daemon=True).start()

    def learn(self, e):
        self.lib.local.user = 0
        with busy.door("intro"):
            try:
                intro.search(self.lib, e)
            except Exception as x:  # noqa: BLE001
                print("lunoriyfin: intro", x)

    def post_ready(self, id):
        self.body()
        ready_film(self.episode(id))
        self.send(200, {"ok": True})

    def give_film(self, id):
        self.file(ready_film(self.episode(id)), "video/mp4", "private, no-cache")

    def post_progress(self):
        said = self.said()
        e = self.episode(said["ep"])
        self.lib.progress(e["id"], float(said["pos"]), e["dur"] or float(said["dur"]))
        self.lib.log("video", max(0, min(60, float(said.get("spent", 0)))))
        self.send(200, {"ok": True})

    def post_mark(self):
        said = self.said()
        self.lib.mark([self.episode(i)["id"] for i in said["ids"][:3000]], bool(said["seen"]))
        self.send(200, {"ok": True})

    def post_like(self, id):
        self.body()
        if self.lib.show(int(id))["name"]:
            self.lib.like(int(id))
        self.send(200, {"ok": True})

    # ---- music
    def get_music(self):
        self.send(200, {"tracks": [slim(t) for t in self.lib.rows("select * from track order by folder, artist collate nocase, title collate nocase")], "playlists": [slim(p) for p in self.lib.playlists()]})

    def get_playlist(self, id):
        p = next((p for p in self.lib.playlists() if p["id"] == int(id)), None)
        self.send(200, {"playlist": slim(p), "tracks": [slim(t) for t in self.lib.playlist(int(id))]}) if p else self.refuse(404, "Not found")

    def post_playlist(self, id=None):
        said = self.said()
        if id is None:
            return self.send(200, {"id": self.lib.new_playlist(str(said.get("name", "")), [int(t) for t in said.get("tracks", [])][:2000])})
        id = int(id)
        if "add" in said:
            self.lib.add_to_playlist(id, [int(t) for t in said["add"]][:2000])
        if "take" in said:
            self.lib.take_from_playlist(id, int(said["take"]))
        if "name" in said or "shared" in said or said.get("delete"):
            self.lib.change_playlist(id, said.get("name"), None if said.get("shared") is None else int(bool(said["shared"])), bool(said.get("delete")))
        self.send(200, {"ok": True})

    def give_song(self, id):
        t = self.lib.one("select path from track where id=?", int(id))
        self.file(t["path"], {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".flac": "audio/flac", ".opus": "audio/ogg"}.get(os.path.splitext(t["path"])[1].lower())) if t else self.refuse(404, "Not found")

    def post_heard(self, id):
        said = self.said()
        if self.lib.one("select 1 from track where id=?", int(id)):
            if said.get("begin"):
                self.lib.hear(int(id))
            self.lib.log("music", max(0, min(60, float(said.get("spent", 0)))))
        self.send(200, {"ok": True})

    def post_wish(self):
        for k, v in self.said().items():
            if k in PERSONAL and len(json.dumps(v)) < 50_000:
                self.lib.run("insert or replace into wish values(?,?,?)", self.me["id"], k, json.dumps(v))
        self.send(200, {"ok": True})

    # ---- pictures and books
    def give_art(self, name):
        if not re.fullmatch(r"[\w-]+\.\w{2,5}", name) or not self.lib.one("""select 1 where exists(select 1 from show where poster=?1 or backdrop=?1) or exists(select 1 from ep where thumb=?1)
                or exists(select 1 from track where cover=?1) or exists(select 1 from book where cover=?1)""", name):
            return self.refuse(404, "Not found")
        self.file(ART / name)

    def get_books(self):
        found = self.lib.rows("select * from book")
        self.send(200, {"books": [slim(b) for b in sorted(found, key=lambda b: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", Path(b["path"]).stem.rpartition(" - ")[2].lower())])]})

    def bound(self, id):
        b = self.lib.one("select * from book where id=?", int(id))
        if not b:
            raise accounts.Refused("This book is not there")
        return b, Epub(b["path"])

    def get_book(self, id):
        b, e = self.bound(id)
        self.send(200, {"book": slim(b), "chapters": [quote(c) for c in e.chapters], "sizes": e.sizes})

    def give_book(self, id, *path):
        _b, e = self.bound(id)
        name = normpath("/".join(path))
        try:
            data = e.zip.read(name)
        except KeyError:
            return self.refuse(404, "Not found")
        kind = "text/html; charset=utf-8" if name.endswith((".xhtml", ".html", ".htm")) else mimetypes.guess_type(name)[0] or "application/octet-stream"
        if kind.startswith("text/html"):   # scripts never run, see the policy; the look is ours
            data = re.sub(rb"<\?xml[^>]*\?>", b"", data)
            data = re.sub(rb"<(title|script|style)([^>]*)/>", rb"<\1\2></\1>", data)
            data = re.sub(rb"</head>", LOOK.encode() + b"</head>", data, count=1, flags=re.I) if re.search(rb"</head>", data, re.I) else LOOK.encode() + data
        self.send(200, data, kind, Content_Security_Policy=BOOK_POLICY, Cache_Control="private, max-age=3600")

    def post_reading(self, id):
        said = self.said()
        if self.lib.one("select 1 from book where id=?", int(id)):
            self.lib.read_to(int(id), int(said["chapter"]), float(said["place"]), max(0, min(1, float(said["part"]))))
            self.lib.log("book", max(0, min(30, float(said.get("spent", 0)))))
        self.send(200, {"ok": True})

    # ---- own profile
    def post_profile(self):
        said = self.said()
        if said.get("password") is not None:
            if not accounts.check(self.lib, self.me["name"], str(said.get("old", ""))):
                raise accounts.Refused("The current password is wrong")
            accounts.change(self.lib, self.me["id"], password=str(said["password"]))
            token = accounts.sign_in(self.lib, self.me["id"], self.device())
            return self.send(200, {"ok": True}, Set_Cookie=f"lunoriyfin={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=5184000")
        accounts.change(self.lib, self.me["id"], name=said.get("name"), bio=said.get("bio"))
        self.send(200, {"ok": True})

    def put_picture(self, kind, id=None):
        if kind not in accounts.SIZES or id is not None and int(id) != self.me["id"] and self.me["role"] != "admin":
            return self.refuse(403, "Not allowed")
        data, id = self.body(accounts.LIMIT), int(id or self.me["id"])
        self.send(200, accounts.picture(self.lib, id, kind, data) if data else accounts.no_picture(self.lib, id, kind))

    # ---- administration
    def admin_get_all(self):
        now = time.time()
        disk = shutil.disk_usage(DATA)
        n = {k: self.lib.one(f"select count(*) from {t}")[0] for k, t in (("Series", "series"), ("Episodes", "episode"), ("Songs", "song"), ("Books", "epub"))}
        self.send(200, {"users": [self.person(u) | {k: u[k] for k in ("seen", "secs", "libs", "devices", "watching")} for u in accounts.overview(self.lib)],
                        "libraries": accounts.libraries(self.lib), "counts": n, "status": self.server.words, "free": disk.free, "whole": disk.total, "cache": sum(f.stat().st_size for f in CACHE.glob("*.mp4")) if CACHE.exists() else 0,
                        "missing": self.lib.one("select count(*) from series where poster is null or about=''")[0], "online": self.lib.common["online"], "up": now - self.server.since, "server": self.lib.common["name"]})

    def admin_post_user(self, id=None):
        said = self.said()
        if id is None:
            id = accounts.create(self.lib, str(said.get("name", "")), str(said.get("password", "")), said.get("role", "user"))
        elif said.get("delete"):
            if int(id) == self.me["id"]:
                raise accounts.Refused("You cannot delete yourself")
            accounts.remove(self.lib, int(id))
        else:
            if said.get("role") == "user" and int(id) == self.me["id"]:
                raise accounts.Refused("You cannot take the role away from yourself")
            accounts.change(self.lib, int(id), said.get("name"), said.get("password") or None, said.get("role"))
        if "libs" in said and accounts.user(self.lib, int(id)):
            self.lib.run("delete from library_user where user=?", int(id))
            for l in said["libs"]:
                self.lib.run("insert or ignore into library_user values(?,?)", int(l), int(id))
        self.send(200, {"id": int(id)})

    def admin_post_library(self, id=None):
        said = self.said()
        if id and said.get("delete"):
            accounts.remove_library(self.lib, int(id))
        else:
            id = accounts.save_library(self.lib, id and int(id), str(said.get("name", "")), said.get("kind", "video"), str(said.get("path", "")), bool(said.get("everyone", True)), said.get("users", []))
        self.server.scan()
        self.send(200, {"ok": True})

    def admin_post_refresh(self):
        said = self.said()
        if said.get("what") == "meta":
            meta.again(self.lib, said.get("show") and int(said["show"]))
        self.server.scan()
        self.send(200, {"ok": True})

    def admin_post_server(self):
        said = self.said()
        if "name" in said:
            self.lib.save("name", str(said["name"]).strip()[:40] or "Lunoriyfin")
        if "online" in said:
            self.lib.save("online", bool(said["online"]))
        self.send(200, {"ok": True})

    def admin_get_folders(self):
        path = os.path.normpath(self.ask.get("path") or "/srv")
        try:
            inside = sorted((e.name for e in os.scandir(path) if e.is_dir() and not e.name.startswith(".")), key=str.lower)
        except OSError:
            raise accounts.Refused("This folder cannot be opened") from None
        self.send(200, {"path": path, "parent": os.path.dirname(path), "folders": inside})


class Server(ThreadingHTTPServer):
    daemon_threads, allow_reuse_address, request_queue_size = True, True, 64

    def __init__(self, address, lib):
        self.lib, self.words, self.since = lib, "", time.time()
        lib.status = lambda w: setattr(self, "words", w)
        super().__init__(address, type("Bound", (Handler,), {"lib": lib}))

    def scan(self):
        self.lib.common |= {n: json.loads(v) for n, v in self.lib.rows("select name,value from setting")}
        self.lib.scan()

    def handle_error(self, _r, _a):
        pass

    def often(self):
        while True:
            self.scan()
            time.sleep(600)


def address():
    """How others in the network reach this computer."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))   # nothing is sent, this only asks which way out would be taken
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def reach(port):
    """The address for others. The name stays the same when the router hands out new numbers; Apple devices and most others find it."""
    ip, name = address(), socket.gethostname().split(".")[0].lower() + ".local"
    known = False
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:   # ask the way a phone in the network would ask
        try:
            s.settimeout(1)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
            s.sendto(b"\0\1\0\0\0\1\0\0\0\0\0\0" + b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0\0\1\0\1", ("224.0.0.251", 5353))
            answer = s.recv(1500)
            known = answer[6:8] == b"\0\1" and answer.endswith(b"\0\x04" + socket.inet_aton(ip))
        except OSError:
            pass
    return f"http://{name if known else ip}:{port}", f"http://{ip}:{port}"


def main():
    lib = Library()
    if not accounts.users(lib):   # otherwise the first visitor from the network could make themselves administrator
        print("Lunoriyfin: first create your account in the app, then switch on the network there.", file=sys.stderr)
        sys.exit(3)
    host, port = os.environ.get("LUNORIYFIN_HOST", "0.0.0.0"), int(os.environ.get("LUNORIYFIN_PORT") or lib.common["port"])
    server = Server((host, port), lib)
    threading.Thread(target=server.often, daemon=True).start()
    print(f"Lunoriyfin: http://{address()}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
