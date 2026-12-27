"""Everything Lunoriyfin knows: scans the media folder and keeps it in its own small database."""
import fcntl
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from posixpath import dirname, join, normpath
from urllib.parse import unquote
from xml.etree import ElementTree

DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "lunoriyfin"
ART = DATA / "art"
VIDEO = {".mkv", ".mp4", ".m4v", ".webm", ".avi", ".mov", ".ts"}
AUDIO = {".mp3", ".flac", ".m4a", ".ogg", ".opus", ".wav", ".aac"}
DEFAULTS = {"online": True, "autoplay": True, "autoskip": False, "volume": 100, "sort": "name", "share": False, "port": 8097, "name": "Lunoriyfin"}
PERSONAL = {"autoplay", "autoskip", "volume", "sort", "font", "queue"}   # everybody has their own
FOLDERS = (("Anime", "video", "/srv/media/Anime"), ("Music", "music", "/srv/media/Musik"), ("Books", "books", "/srv/media/epub"))
SCHEMA = """
create table if not exists series(id integer primary key, path text unique, name text, year int, imdb text, anilist int, about text default '', genres text default '',
  score int, studio text default '', color text, poster text, backdrop text, fetched int default 0, added real, lib int);
create table if not exists episode(id integer primary key, show int, path text unique, season int, num int, lang text default '', title text default '', about text default '',
  aired text default '', dur real default 0, height int default 0, size int, mtime real, thumb text,
  intro_a real, intro_b real, outro_a real, probed int default 0, marked int default 0);
create index if not exists episode_show on episode(show, season, num);
create table if not exists song(id integer primary key, path text unique, title text, artist text default '', album text default '', folder text, dur real default 0,
  mtime real, cover text, lib int);
create table if not exists epub(id integer primary key, path text unique, title text, author text default '', cover text, mtime real, lib int);
create table if not exists setting(name text primary key, value text);

create table if not exists library(id integer primary key, name text, kind text, path text, everyone int default 1);
create table if not exists library_user(lib int, user int, primary key(lib, user));
create table if not exists user(id integer primary key, name text unique collate nocase, pass text, role text default 'user', avatar text, banner text, bio text default '', created real, seen real default 0);
create table if not exists session(token text primary key, user int, created real, last real, place text default '');
create table if not exists wish(user int, name text, value text, primary key(user, name));

create table if not exists watched(user int, ep int, pos real default 0, seen int default 0, last real default 0, primary key(user, ep));
create table if not exists liked(user int, show int, primary key(user, show));
create table if not exists heard(user int, track int, plays int default 0, last real default 0, primary key(user, track));
create table if not exists reading(user int, book int, chapter int default 0, place real default 0, part real default 0, last real default 0, primary key(user, book));
create table if not exists spent(user int, day text, kind text, secs real, primary key(user, day, kind));
create table if not exists playlist(id integer primary key, user int, name text, made real, shared int default 0);
create table if not exists playlist_track(list int, track int, at int, primary key(list, track));
"""
# Every question goes through these views. They show the state of the person who asks and only the libraries that person may see.
VIEWS = """
create temp view seen_libs as select id from library l where sees_all() or me()>0 and (l.everyone or exists(select 1 from library_user u where u.lib=l.id and u.user=me()));
create temp view show as select s.id, s.path, s.name, s.year, s.imdb, s.anilist, s.about, s.genres, s.score, s.studio, s.color, s.poster, s.backdrop, s.fetched, s.added, s.lib,
  exists(select 1 from liked f where f.user=me() and f.show=s.id) fav from series s where s.lib in (select id from seen_libs);
create temp view ep as select e.id, e.show, e.path, e.season, e.num, e.lang, e.title, e.about, e.aired, e.dur, e.height, e.size, e.mtime, e.thumb, e.intro_a, e.intro_b, e.outro_a, e.probed, e.marked,
  coalesce(w.pos,0) pos, coalesce(w.seen,0) seen, coalesce(w.last,0) last from episode e join series s on s.id=e.show left join watched w on w.user=me() and w.ep=e.id where s.lib in (select id from seen_libs);
create temp view track as select t.id, t.path, t.title, t.artist, t.album, t.folder, t.dur, t.mtime, t.cover, t.lib, coalesce(h.plays,0) plays, coalesce(h.last,0) last
  from song t left join heard h on h.user=me() and h.track=t.id where t.lib in (select id from seen_libs);
create temp view book as select b.id, b.path, b.title, b.author, b.cover, b.mtime, b.lib, coalesce(r.chapter,0) chapter, coalesce(r.place,0) place, coalesce(r.part,0) part, coalesce(r.last,0) last
  from epub b left join reading r on r.user=me() and r.book=b.id where b.lib in (select id from seen_libs);
create temp view day as select day, kind, secs from spent where user=me();
"""


def parse_show(folder):
    """'Charlotte (2015) [imdbid-tt4574736]' -> name, year and the ids in brackets"""
    ids = dict(re.findall(r"\[(\w+?)id-(\w+)\]", folder))
    bare = re.sub(r"\s*\[[^\]]*\]", "", folder).strip()
    year = re.search(r"\((\d{4})[^)]*\)\s*$", bare)
    return re.sub(r"\s*\(\d{4}[^)]*\)\s*$", "", bare), int(year[1]) if year else None, ids.get("imdb"), int(ids["anilist"]) if ids.get("anilist", "").isdigit() else None


def parse_episode(name, folder):
    found = re.search(r"[Ss](\d+)\s*[Ee](\d+)", name)
    lang = re.search(r"\(((?:German|English|Japanese) (?:Dub|Sub))\)", name)
    if found:
        season, num = int(found[1]), int(found[2])
    else:
        place, number = re.search(r"(?:Season|Staffel)\s*(\d+)", folder), re.search(r"(?:Episode|Folge|Ep\.?)\s*(\d+)", name, re.I) or re.match(r"(\d+)\b", name)
        season, num = int(place[1]) if place else 1, int(number[1]) if number else 1
    return season, num, lang[1] if lang else ""


def walk(folder, kinds):
    """Files below a folder, without hidden folders such as unfinished downloads."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for e in entries:
        if e.name.startswith("."):
            continue
        if e.is_dir():
            yield from walk(e.path, kinds)
        elif os.path.splitext(e.name)[1].lower() in kinds:
            yield e


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path], capture_output=True, timeout=30).stdout
    try:
        info = json.loads(out)
    except ValueError:
        return {}, []
    return info.get("format", {}), info.get("streams", [])


class Library:
    """Reading happens in the main thread, scanning in one worker. `changed` is called from the worker whenever there is something new to see."""

    def __init__(self, changed=lambda: None, status=lambda text: None):
        ART.mkdir(parents=True, exist_ok=True)
        self.lock, self.local, self.ready = threading.RLock(), threading.local(), False
        self.changed, self.status, self.busy, self.stop = changed, status, False, False
        self.common = DEFAULTS | {n: json.loads(v) for n, v in self.rows("select name,value from setting")}
        self.settings = dict(self.common)

    def prepare(self, db):
        """Tables from before there were accounts get their new names; what was watched goes to the first account."""
        with self.lock:
            old = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            if "ep" in old and "user" not in old and not (DATA / "before-accounts.db").exists():   # a copy, just in case
                copy = sqlite3.connect(DATA / "before-accounts.db")
                db.backup(copy)
                copy.close()
            if "ep" in old and "episode" not in old:
                for a, b in (("show", "series"), ("ep", "episode"), ("track", "song"), ("book", "epub")):
                    db.execute(f"alter table {a} rename to {b}")
                for t in ("series", "song", "epub"):
                    db.execute(f"alter table {t} add column lib int")
                db.execute("drop index if exists ep_show")
            db.executescript(SCHEMA)
            if "ep" in old:
                db.executescript("""insert or ignore into watched select 0, id, pos, seen, last from episode where last>0 or seen;
                  insert or ignore into liked select 0, id from series where fav; insert or ignore into heard select 0, id, plays, last from song where plays>0;
                  insert or ignore into reading select 0, id, chapter, place, part, last from epub where last>0;""")
                if "day" in old:
                    db.executescript("insert or ignore into spent select 0, day, kind, secs from day; drop table day;")
            if not db.execute("select 1 from library").fetchone() and not db.execute("select 1 from setting where name='libraries'").fetchone():
                was = {n: json.loads(v) for n, v in db.execute("select name,value from setting where name in ('video','music','books')")}
                for name, kind, path in FOLDERS:
                    for p in was.get(kind, [path]):
                        if os.path.isdir(p):
                            db.execute("insert into library(name,kind,path) values(?,?,?)", (name, kind, p))
                db.execute("insert or replace into setting values('libraries','true')")
            for t, kind in (("series", "video"), ("song", "music"), ("epub", "books")):
                db.execute(f"update {t} set lib=(select id from library where kind=? and {t}.path like path || '/%') where lib is null", (kind,))

    # ---- who is asking: 0 is the app itself (scanning), None nobody
    @property
    def user(self):
        return getattr(self.local, "user", 0)

    def act(self, user, role=""):
        self.local.user, self.local.all = user or -1, role == "admin"

    @property
    def db(self):
        if not hasattr(self.local, "db"):
            self.local.db = db = sqlite3.connect(DATA / "lunoriyfin.db", timeout=20, isolation_level=None)
            db.row_factory = sqlite3.Row
            db.execute("pragma journal_mode=wal")
            db.execute("pragma synchronous=normal")
            with self.lock:
                if not self.ready:
                    self.prepare(db)
                    self.ready = True
            db.create_function("me", 0, lambda: self.user)
            db.create_function("sees_all", 0, lambda: int(self.user == 0 or getattr(self.local, "all", False)))
            db.executescript(VIEWS)
        return self.local.db

    def rows(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def run(self, sql, *args):
        with self.lock:
            return self.db.execute(sql, args)

    def save(self, name, value):
        self.settings[name] = value
        if name in PERSONAL:
            return self.run("insert or replace into wish values(?,?,?)", max(0, self.user), name, json.dumps(value))
        self.common[name] = value
        self.run("insert or replace into setting values(?,?)", name, json.dumps(value))

    def wishes(self):
        """Settings as the current person has them."""
        return self.common | {n: json.loads(v) for n, v in self.rows("select name, value from wish where user=?", max(0, self.user))}

    # ---- questions the pages ask
    def shows(self, sort="name", genre=None):
        order = {"name": "s.name collate nocase", "new": "s.added desc", "score": "s.score desc", "year": "s.year desc"}[sort]
        return self.rows(f"""select s.*, count(e.id) total, sum(e.seen) seen, max(e.last) last from show s join ep e on e.show=s.id
            where ?1 is null or ',' || s.genres || ',' like '%,' || ?1 || ',%' group by s.id order by {order}""", genre)

    def genres(self):
        return sorted({g for r in self.rows("select genres from show") for g in r[0].split(",") if g})

    def show(self, id):
        return self.one("select s.*, count(e.id) total, sum(e.seen) seen, sum(e.dur) dur from show s left join ep e on e.show=s.id where s.id=?", id)

    def episodes(self, show):
        """Real seasons first, specials last."""
        return self.rows("select * from ep where show=? order by season=0, season, num, lang", show)

    def next_episode(self, show):
        """Where to go on: a started episode, else the one after the last watched, else the first."""
        eps = self.episodes(show)
        begun = max((e for e in eps if e["last"]), key=lambda e: e["last"], default=None)
        if not begun:
            return next((e for e in eps if not e["seen"]), eps[0] if eps else None)
        if not begun["seen"]:
            return begun
        after = eps[eps.index(begun) + 1:]
        return next((e for e in after if not e["seen"]), None)

    def after(self, ep):
        eps = self.episodes(ep["show"])
        i = next((i for i, e in enumerate(eps) if e["id"] == ep["id"]), len(eps))
        return next((e for e in eps[i + 1:] if (e["season"], e["num"]) != (ep["season"], ep["num"])), None)

    def before(self, ep):
        eps = self.episodes(ep["show"])
        i = next((i for i, e in enumerate(eps) if e["id"] == ep["id"]), 0)
        return next((e for e in reversed(eps[:i]) if (e["season"], e["num"]) != (ep["season"], ep["num"])), None)

    def going_on(self, limit=16):
        found = []
        for r in self.rows("select show, max(last) l from ep where last>0 group by show order by l desc limit 40"):
            e = self.next_episode(r[0])
            if e:
                found.append((self.show(r[0]), e))
        return found[:limit]

    def search(self, text):
        words = [f"%{w}%" for w in text.split()]
        if not words:
            return [], [], [], []

        def ask(sql, field, limit):
            return self.rows(f"{sql} where {' and '.join([field + ' like ?'] * len(words))} limit {limit}", *words)
        return (ask("select * from show", "(name || ' ' || genres || ' ' || studio)", 12), ask("select e.*, s.name sname from ep e join show s on s.id=e.show", "e.title", 12),
                ask("select * from track", "(title || ' ' || artist || ' ' || album)", 12), ask("select * from book", "(title || ' ' || author)", 12))

    def progress(self, ep, pos, dur):
        """Credits count as watched, the first seconds do not count as started."""
        seen = dur > 0 and pos > dur * .9
        self.run("""insert into watched values(?,?,?,?,?) on conflict(user, ep) do update set pos=excluded.pos, seen=max(seen,excluded.seen), last=excluded.last""",
                 self.user, ep, 0 if seen or pos < 15 else pos, int(seen), time.time())

    def log(self, kind, secs):
        """How long was watched, heard or read today."""
        if secs >= 1:
            self.run("insert into spent values(?,?,?,?) on conflict(user, day, kind) do update set secs=secs+excluded.secs", self.user, time.strftime("%Y-%m-%d"), kind, min(secs, 900))

    def mark(self, ids, seen):
        for i in ids:
            if seen:
                self.run("insert into watched values(?,?,0,1,0) on conflict(user, ep) do update set pos=0, seen=1", self.user, i)
            else:
                self.run("delete from watched where user=? and ep=?", self.user, i)

    def like(self, show):
        if not self.run("delete from liked where user=? and show=?", self.user, show).rowcount:
            self.run("insert into liked values(?,?)", self.user, show)

    def hear(self, track):
        self.run("insert into heard values(?,?,1,?) on conflict(user, track) do update set plays=plays+1, last=excluded.last", self.user, track, time.time())

    def read_to(self, book, chapter, place, part):
        self.run("insert or replace into reading values(?,?,?,?,?,?)", self.user, book, chapter, place, part, time.time())

    # ---- playlists
    def playlists(self):
        return self.rows("""select p.*, u.name owner, count(t.id) total, coalesce(sum(t.dur),0) dur, p.user=me() mine,
            (select t2.cover from playlist_track x join track t2 on t2.id=x.track where x.list=p.id and t2.cover<>'' order by x.at limit 1) cover
            from playlist p left join user u on u.id=p.user left join playlist_track i on i.list=p.id left join track t on t.id=i.track where p.user=me() or p.shared group by p.id order by p.made""")

    def playlist(self, id):
        return self.rows("select t.* from playlist_track i join track t on t.id=i.track join playlist p on p.id=i.list where i.list=? and (p.user=me() or p.shared) order by i.at", id)

    def owns(self, id):
        return bool(self.one("select 1 from playlist where id=? and user=me()", id))

    def new_playlist(self, name, tracks=(), shared=0):
        id = self.run("insert into playlist(user,name,made,shared) values(?,?,?,?)", self.user, name.strip()[:80] or "Playlist", time.time(), shared).lastrowid
        self.add_to_playlist(id, tracks)
        return id

    def add_to_playlist(self, id, tracks):
        if self.owns(id):
            at = self.one("select coalesce(max(at),0) from playlist_track where list=?", id)[0]
            for i, t in enumerate(tracks, 1):
                self.run("insert or ignore into playlist_track values(?,?,?)", id, t, at + i)

    def take_from_playlist(self, id, track):
        if self.owns(id):
            self.run("delete from playlist_track where list=? and track=?", id, track)

    def change_playlist(self, id, name=None, shared=None, delete=False):
        if not self.owns(id):
            return
        if delete:
            self.run("delete from playlist_track where list=?", id)
            self.run("delete from playlist where id=?", id)
        else:
            self.run("update playlist set name=coalesce(?,name), shared=coalesce(?,shared) where id=?", name and name.strip()[:80], shared, id)

    # ---- scanning
    def scan(self):
        if self.busy:
            return
        self.busy = True
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        guard = open(DATA / "scan.lock", "w")
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:   # the app and the server never look for files at the same time
            self.busy = False
            return
        try:
            if any([self.scan_video(), self.scan_music(), self.scan_books()]):
                self.changed()
            self.read_files()
            if self.common["online"]:
                from . import meta
                meta.fetch(self)
                meta.songs(self)
            self.make_thumbs()
        except Exception:  # noqa: BLE001  a broken file or network must never take the app down
            import traceback
            traceback.print_exc()
        finally:
            guard.close()
            self.busy = False
            self.status("")
            self.changed()

    def reachable(self, kind):   # an unmounted drive is not an empty library
        return [l for l in self.rows("select * from library where kind=?", kind) if os.path.isdir(l["path"]) and any(os.scandir(l["path"]))]

    def forget(self, table, roots, found):
        gone = [r["id"] for r in self.rows(f"select id, path from {table}") if r["path"] not in found and any(r["path"].startswith(x["path"] + "/") for x in roots)]
        for i in gone:
            self.run(f"delete from {table} where id=?", i)
        return bool(gone)

    def scan_video(self):
        roots, news, found, young = self.reachable("video"), False, set(), time.time() - 8
        for root in roots:
            for place in sorted(os.scandir(root["path"]), key=lambda e: e.name):
                if place.name.startswith("."):
                    continue
                files = list(walk(place.path, VIDEO)) if place.is_dir() else [place] if os.path.splitext(place.name)[1].lower() in VIDEO else []
                if not files:
                    continue
                show = self.one("select id from series where path=?", place.path)
                if not show:
                    name, year, imdb, anilist = parse_show(place.name if place.is_dir() else os.path.splitext(place.name)[0])
                    self.run("insert into series(path,name,year,imdb,anilist,added,lib) values(?,?,?,?,?,?,?)", place.path, name, year, imdb, anilist, max(f.stat().st_mtime for f in files), root["id"])
                    show, news = self.one("select id from series where path=?", place.path), True
                known = {r["path"]: r for r in self.rows("select * from episode where show=?", show["id"])}
                paths = {f.path for f in files}
                for f in files:
                    s = f.stat()
                    found.add(f.path)
                    old = known.get(f.path)
                    if old and old["size"] == s.st_size and abs(old["mtime"] - s.st_mtime) < 2 or s.st_mtime > young:
                        continue
                    season, num, lang = parse_episode(f.name, os.path.basename(os.path.dirname(f.path)))
                    news = True
                    moved = next((r for r in known.values() if r["path"] not in paths and (r["season"], r["num"]) == (season, num)), None)
                    if old or moved:   # a better file for the same episode keeps what was watched
                        self.run("update episode set path=?, season=?, num=?, lang=?, size=?, mtime=?, probed=0, thumb=null, marked=0, intro_a=null, intro_b=null, outro_a=null where id=?",
                                 f.path, season, num, lang, s.st_size, s.st_mtime, (old or moved)["id"])
                    else:
                        self.run("insert or ignore into episode(show,path,season,num,lang,size,mtime) values(?,?,?,?,?,?,?)", show["id"], f.path, season, num, lang, s.st_size, s.st_mtime)
                        self.run("update series set added=max(added,?), fetched=min(fetched,1) where id=?", s.st_mtime, show["id"])
        news |= self.forget("episode", roots, found)
        self.run("delete from series where id not in (select show from episode)")
        return news

    def scan_music(self):
        roots, known, found, new = self.reachable("music"), {r["path"]: r["mtime"] for r in self.rows("select path,mtime from song")}, set(), []
        home = {}
        for root in roots:
            for f in walk(root["path"], AUDIO):
                found.add(f.path)
                if abs(known.get(f.path, 0) - f.stat().st_mtime) > 2:
                    new.append((f.path, f.stat().st_mtime))
                    home[f.path] = root["id"]
        with ThreadPoolExecutor(6) as pool:
            for path, mtime, tags, dur, cover in pool.map(self.read_track, new):
                name = os.path.splitext(os.path.basename(path))[0].strip()
                artist, _, title = name.rpartition(" - ")
                self.run("""insert into song(path,title,artist,album,folder,dur,mtime,cover,lib) values(?,?,?,?,?,?,?,?,?) on conflict(path) do update set
                    title=excluded.title, artist=excluded.artist, album=excluded.album, dur=excluded.dur, mtime=excluded.mtime, cover=excluded.cover""",
                         path, (tags.get("title") or title or name).strip(), (tags.get("artist") or artist).strip(), (tags.get("album") or "").strip(),
                         os.path.basename(os.path.dirname(path)), dur, mtime, cover, home[path])
        return self.forget("song", roots, found) or bool(new)

    def read_track(self, item):
        path, mtime = item
        try:
            form, streams = probe(path)
        except subprocess.TimeoutExpired:
            form, streams = {}, []
        tags = {k.lower(): v for s in [*streams, form] for k, v in s.get("tags", {}).items()}
        cover = None
        if any(s.get("codec_type") == "video" for s in streams):
            cover = f"track-{hash_name(path)}.jpg"
            done = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", path, "-an", "-frames:v", "1", "-vf", "scale='min(600,iw)':-2", "-q:v", "3", str(ART / cover)], capture_output=True)
            cover = cover if done.returncode == 0 else None
        return path, mtime, tags, float(form.get("duration") or 0), cover

    def scan_books(self):
        roots, known, found, new = self.reachable("books"), {r["path"]: r["mtime"] for r in self.rows("select path,mtime from epub")}, set(), False
        for root in roots:
            for f in walk(root["path"], {".epub"}):
                found.add(f.path)
                if abs(known.get(f.path, 0) - f.stat().st_mtime) < 2:
                    continue
                new, title, author, cover = True, os.path.splitext(f.name)[0], "", None
                try:
                    book = Epub(f.path)
                    title, author = book.title or title, book.author
                    if book.cover:
                        cover = f"book-{hash_name(f.path)}{os.path.splitext(book.cover)[1].lower()}"
                        (ART / cover).write_bytes(book.zip.read(book.cover))
                except (KeyError, ValueError, OSError, zipfile.BadZipFile, ElementTree.ParseError) as e:
                    print("lunoriyfin: book", f.path, e)
                self.run("""insert into epub(path,title,author,cover,mtime,lib) values(?,?,?,?,?,?) on conflict(path) do update set
                    title=excluded.title, author=excluded.author, cover=excluded.cover, mtime=excluded.mtime""", f.path, title, author, cover, f.stat().st_mtime, root["id"])
        return self.forget("epub", roots, found) or new

    def read_files(self):
        todo = self.rows("select id, path from episode where probed=0")
        if not todo:
            return
        self.status("Reading files")

        def read(r):
            try:
                form, streams = probe(r["path"])
            except subprocess.TimeoutExpired:
                form, streams = {}, []
            return r["id"], float(form.get("duration") or 0), max((s.get("height") or 0 for s in streams if s.get("codec_type") == "video"), default=0)
        with ThreadPoolExecutor(6) as pool:
            for id, dur, height in pool.map(read, todo):
                self.run("update episode set dur=?, height=?, probed=1 where id=?", dur, height, id)
        self.changed()

    def make_thumbs(self):
        """A picture out of every episode, taken from the file itself."""
        todo = self.rows("select id, path, dur from episode where thumb is null and dur>0 order by show, season=0, season, num")
        done, told = 0, time.time()
        with ThreadPoolExecutor(4) as pool:
            for r, name in pool.map(lambda r: (r, self.thumb(r)), todo):
                self.run("update episode set thumb=? where id=?", name, r["id"])
                done += 1
                if time.time() - told > 2:
                    told = time.time()
                    self.status(f"Making previews · {done} of {len(todo)}")
                    if done < 60:
                        self.changed()

    def thumb(self, r):
        if self.stop:
            return None
        name = f"ep-{hash_name(r['path'])}.jpg"
        for part in (.32, .47, .61):   # a black or empty picture gets a second and a third try
            subprocess.run(["nice", "ffmpeg", "-nostdin", "-v", "error", "-y", "-threads", "1", "-ss", str(r["dur"] * part), "-i", r["path"], "-an", "-sn", "-frames:v", "1",
                            "-vf", "scale=480:270:force_original_aspect_ratio=increase,crop=480:270", "-q:v", "4", str(ART / name)], capture_output=True)
            if (ART / name).exists() and (ART / name).stat().st_size > 9000:
                break
        return name if (ART / name).exists() else ""


def hash_name(text):
    import hashlib
    return hashlib.sha1(text.encode()).hexdigest()[:16]


class Epub:
    def __init__(self, path):
        self.zip = zipfile.ZipFile(path)
        ns = {"c": "urn:oasis:names:tc:opendocument:xmlns:container", "o": "http://www.idpf.org/2007/opf", "d": "http://purl.org/dc/elements/1.1/"}
        opf = ElementTree.fromstring(self.zip.read("META-INF/container.xml")).find(".//c:rootfile", ns).get("full-path")
        root, base = ElementTree.fromstring(self.zip.read(opf)), dirname(opf)
        items = {i.get("id"): i for i in root.iterfind(".//o:manifest/o:item", ns)}

        def full(item):
            return normpath(join(base, unquote(item.get("href"))))
        self.title, self.author = (root.findtext(f".//d:{n}", "", ns).strip() for n in ("title", "creator"))
        self.chapters = [full(items[r.get("idref")]) for r in root.iterfind(".//o:spine/o:itemref", ns) if r.get("idref") in items]
        named = next((m.get("content") for m in root.iterfind(".//o:metadata/o:meta", ns) if m.get("name") == "cover"), None)
        pictures = [i for i in items.values() if "image" in (i.get("media-type") or "")]
        cover = next((i for test in (lambda i: "cover-image" in (i.get("properties") or ""), lambda i: i.get("id") == named, lambda i: "cover" in i.get("href").lower())
                      for i in pictures if test(i)), None)
        self.cover = full(cover) if cover is not None else None
        self.sizes = [self.zip.getinfo(c).file_size if c in self.zip.NameToInfo else 1 for c in self.chapters]
