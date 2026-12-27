"""People: accounts with passwords, roles, pictures, and who may see which library. Used by the app and by the server."""
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

from .library import DATA

FACES = DATA / "profile"
MOVING = {"gif", "mov,mp4,m4a,3gp,3g2,mj2", "matroska,webm", "apng"}
FORMATS = "gif,apng,png_pipe,jpeg_pipe,webp_pipe,image2,mov,mp4,matroska,webm"
SIZES = {"avatar": (256, 256), "banner": (1280, 360)}
LIMIT = 60 * 1024 * 1024
KINDS = {"video", "music", "books"}


class Refused(Exception):
    """Something a person asked for that is not possible; the text is shown to them."""


def seal(password):
    salt = secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=2 ** 26).hex()


def fits(password, sealed):
    salt, _, key = (sealed or "00:00").partition(":")
    return hmac.compare_digest(hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 15, r=8, p=1, maxmem=2 ** 26).hex(), key)


def users(lib):
    return lib.rows("select * from user order by role<>'admin', name")


def user(lib, id):
    return lib.one("select * from user where id=?", id)


def good_name(name):
    name = " ".join((name or "").split())
    if not 1 <= len(name) <= 32:
        raise Refused("Please choose a name with up to 32 letters")
    return name


def good_password(password):
    if len(password or "") < 6:
        raise Refused("The password needs at least 6 characters")
    return password


def create(lib, name, password, role="user"):
    name, first = good_name(name), not users(lib)
    good_password(password)
    if lib.one("select 1 from user where name=?", name):
        raise Refused("This name is already taken")
    id = lib.run("insert into user(name,pass,role,created) values(?,?,?,?)", name, seal(password), "admin" if first or role == "admin" else "user", time.time()).lastrowid
    if first:   # everything from the time before accounts belongs to the first person
        for t in ("watched", "liked", "heard", "reading", "spent", "wish", "playlist"):
            lib.run(f"update or ignore {t} set user=? where user=0", id)
        gift = DATA / "playlists.json"   # [{"name": …, "songs": [paths]}]
        if gift.exists():
            for p in json.loads(gift.read_text()):
                songs = [r[0] for r in (lib.one("select id from song where path=?", s) for s in p["songs"]) if r]
                l = lib.run("insert into playlist(user,name,made) values(?,?,?)", id, p["name"], time.time()).lastrowid
                for i, s in enumerate(songs):
                    lib.run("insert or ignore into playlist_track values(?,?,?)", l, s, i)
            gift.rename(gift.with_suffix(".done"))
    return id


def check(lib, name, password):
    u = lib.one("select * from user where name=?", " ".join((name or "").split()))
    ok = fits(password or "", u and u["pass"])
    return u if u and ok else None


def change(lib, id, name=None, password=None, role=None, bio=None):
    u = user(lib, id)
    if not u:
        raise Refused("This account does not exist any more")
    if name is not None and good_name(name) != u["name"]:
        if lib.one("select 1 from user where name=? and id<>?", good_name(name), id):
            raise Refused("This name is already taken")
        lib.run("update user set name=? where id=?", good_name(name), id)
    if bio is not None:
        lib.run("update user set bio=? where id=?", bio.strip()[:200], id)
    if password is not None:
        lib.run("update user set pass=? where id=?", seal(good_password(password)), id)
        lib.run("delete from session where user=?", id)
    if role is not None and role != u["role"]:
        if role not in ("admin", "user"):
            raise Refused("There is no such role")
        last_admin(lib, u)
        lib.run("update user set role=? where id=?", role, id)


def last_admin(lib, u):
    if u["role"] == "admin" and lib.one("select count(*) from user where role='admin'")[0] < 2:
        raise Refused("There has to be at least one administrator")


def remove(lib, id):
    u = user(lib, id)
    if not u:
        return
    last_admin(lib, u)
    for t in ("watched", "liked", "heard", "reading", "spent", "wish", "session", "library_user"):
        lib.run(f"delete from {t} where user=?", id)
    lib.run("delete from playlist_track where list in (select id from playlist where user=?)", id)
    lib.run("delete from playlist where user=?", id)
    lib.run("delete from user where id=?", id)
    for kind in SIZES:
        wipe(u[kind])


def overview(lib):
    """Everybody with what an administrator wants to know."""
    out = []
    for u in users(lib):
        now = lib.one("""select s.name, e.season, e.num from watched w join episode e on e.id=w.ep join series s on s.id=e.show where w.user=? and w.last>? and w.pos>0 order by w.last desc limit 1""", u["id"], time.time() - 45)
        out.append({k: u[k] for k in u.keys() if k != "pass"} | {"secs": lib.one("select coalesce(sum(secs),0) from spent where user=? and kind='video'", u["id"])[0], "libs": [r[0] for r in lib.rows("select lib from library_user where user=?", u["id"])],
                                                                "devices": [r[0] for r in lib.rows("select place from session where user=? order by last desc", u["id"])], "watching": now and f"{now[0]} · S{now[1]} E{now[2]}"})
    return out


# ---- staying signed in: only a fingerprint of the key is stored
def fingerprint(token):
    return hashlib.sha256(token.encode()).hexdigest()


def sign_in(lib, id, place=""):
    token = secrets.token_urlsafe(32)
    lib.run("insert into session values(?,?,?,?,?)", fingerprint(token), id, time.time(), time.time(), place[:80])
    lib.run("delete from session where last<?", time.time() - 60 * 86400)
    return token


def who(lib, token):
    if not token:
        return None
    s = lib.one("select u.*, s.last slast from session s join user u on u.id=s.user where s.token=? and s.last>?", fingerprint(token), time.time() - 60 * 86400)
    if s and time.time() - s["slast"] > 60:
        lib.run("update session set last=? where token=?", time.time(), fingerprint(token))
        lib.run("update user set seen=? where id=?", time.time(), s["id"])
    return s


def sign_out(lib, token):
    lib.run("delete from session where token=?", fingerprint(token or ""))


# ---- pictures: png, jpg, webp, gif, mp4, webm; moving ones become a short silent loop
def wipe(info):
    for name in (json.loads(info) if info else {}).values():
        if isinstance(name, str):
            (FACES / name).unlink(missing_ok=True)


def picture(lib, id, kind, data):
    """data: bytes or a path. Stored are a still picture, and for moving ones a clip (browser) and a sheet of frames (app)."""
    w, h = SIZES[kind]
    FACES.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "upload"
        if isinstance(data, bytes):
            if len(data) > LIMIT:
                raise Refused("The file is larger than 60 MB")
            src.write_bytes(data)
        else:
            if os.path.getsize(data) > LIMIT:
                raise Refused("The file is larger than 60 MB")
            src.write_bytes(Path(data).read_bytes())
        safe = ["-protocol_whitelist", "file", "-format_whitelist", FORMATS]
        try:
            found = json.loads(subprocess.run(["ffprobe", "-v", "error", *safe, "-print_format", "json", "-show_format", "-show_streams", "-select_streams", "v:0", str(src)], capture_output=True, timeout=20).stdout or b"{}")
        except (subprocess.TimeoutExpired, ValueError):
            found = {}
        if not found.get("streams"):
            raise Refused("Please use a PNG, JPG, WEBP, GIF, MP4 or WEBM file")
        name, fit = f"{kind}-{id}-{secrets.token_hex(5)}", f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}"
        info = {"still": name + ".jpg"}

        def make(*args):
            try:
                return subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args], capture_output=True, timeout=90).returncode == 0
            except subprocess.TimeoutExpired:
                return False
        if not make(*safe, "-i", str(src), "-an", "-frames:v", "1", "-vf", fit, "-q:v", "2", str(FACES / info["still"])):
            raise Refused("This picture cannot be read")
        if found["format"]["format_name"] in MOVING:
            clip, sheet, (fps, secs) = FACES / (name + ".mp4"), FACES / (name + "-sheet.jpg"), (15, 6) if kind == "avatar" else (10, 4)
            if make(*safe, "-t", str(secs + 2), "-i", str(src), "-an", "-vf", fit + ",format=yuv420p", "-c:v", "libx264", "-crf", "21", "-movflags", "+faststart", str(clip)):
                sw, sh = (128, 128) if kind == "avatar" else (800, 225)
                frames = min(fps * secs, int(float(json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", str(clip)], capture_output=True).stdout)["format"]["duration"]) * fps))
                if frames > 1:
                    cols = 10 if kind == "avatar" else 4
                    make("-i", str(clip), "-an", "-frames:v", "1", "-vf", f"fps={fps},scale={sw}:{sh},trim=end_frame={frames},tile={cols}x{-(-frames // cols)}", "-q:v", "3", str(sheet))
                    info |= {"clip": clip.name, "sheet": sheet.name, "frames": frames, "cols": cols, "fps": fps, "w": sw, "h": sh}
                else:
                    clip.unlink()
    old = user(lib, id)[kind]
    lib.run(f"update user set {kind}=? where id=?", json.dumps(info), id)
    wipe(old)
    return info


def no_picture(lib, id, kind):
    wipe(user(lib, id)[kind])
    lib.run(f"update user set {kind}=null where id=?", id)


# ---- libraries
def libraries(lib):
    out = []
    for l in lib.rows("select * from library order by id"):
        table = {"video": "series", "music": "song", "books": "epub"}[l["kind"]]
        out.append(dict(l) | {"count": lib.one(f"select count(*) from {table} where lib=?", l["id"])[0], "users": [r[0] for r in lib.rows("select user from library_user where lib=?", l["id"])],
                              "there": os.path.isdir(l["path"])})
    return out


def save_library(lib, id=None, name="", kind="video", path="", everyone=True, people=()):
    path = os.path.normpath(path or "")
    if not name.strip():
        raise Refused("Please give the library a name")
    if kind not in KINDS or not os.path.isabs(path) or not os.path.isdir(path):
        raise Refused("This folder does not exist")
    for l in lib.rows("select * from library where id<>?", id or 0):
        if l["path"] == path or path.startswith(l["path"] + "/") or l["path"].startswith(path + "/"):
            raise Refused(f"This folder already belongs to “{l['name']}”")
    if id:
        old = lib.one("select * from library where id=?", id)
        if not old:
            raise Refused("This library does not exist any more")
        if old["path"] != path:
            empty(lib, old)
        lib.run("update library set name=?, path=?, everyone=? where id=?", name.strip()[:60], path, int(everyone), id)
    else:
        id = lib.run("insert into library(name,kind,path,everyone) values(?,?,?,?)", name.strip()[:60], kind, path, int(everyone)).lastrowid
    lib.run("delete from library_user where lib=?", id)
    for u in people:
        lib.run("insert or ignore into library_user values(?,?)", id, int(u))
    return id


def empty(lib, l):
    """Only the entries go. The files in the folder are never touched."""
    if l["kind"] == "video":
        lib.run("delete from episode where show in (select id from series where lib=?)", l["id"])
    lib.run(f"delete from {({'video': 'series', 'music': 'song', 'books': 'epub'})[l['kind']]} where lib=?", l["id"])


def remove_library(lib, id):
    l = lib.one("select * from library where id=?", id)
    if l:
        empty(lib, l)
        lib.run("delete from library_user where lib=?", id)
        lib.run("delete from library where id=?", id)
