"""Covers, texts and episode names from the open databases AniList and TVmaze. Only names and public ids are sent."""
import difflib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .library import ART

FIELDS = """id format title{romaji english} synonyms coverImage{extraLarge color} bannerImage description(asHtml:false) averageScore genres seasonYear
  studios(isMain:true){nodes{name}}"""


def get(url, data=None, tries=3):
    head = {"User-Agent": "Lunoriyfin/1.0", "Accept": "application/json, image/*"} | ({"Content-Type": "application/json"} if data else {})
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, json.dumps(data).encode() if data else None, head), timeout=20) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 429:
                if e.code == 404:
                    return None
                raise
            time.sleep(min(65, int(e.headers.get("Retry-After") or 10)) + 1)
    return None


def plain(text):
    text = html.unescape(re.sub(r"<br\s*/?>", "\n", text or ""))
    text = re.sub(r"\(Source:[^)]*\)|<[^>]+>|\*\*|__|~!.*?!~", "", text, flags=re.S)
    text = re.split(r"\n\s*(?:Note|Notes|Source)\b", text)[0]
    return re.sub(r"\s*\n\s*(\n\s*)*", "\n\n", text).strip()


def bare(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def likeness(show, hit):
    names = [hit["title"]["romaji"], hit["title"]["english"], *hit["synonyms"]]
    best = max(difflib.SequenceMatcher(None, bare(show["name"]), bare(n)).ratio() for n in names if n)
    apart = abs((hit["seasonYear"] or 0) - (show["year"] or 0)) if show["year"] and hit["seasonYear"] else 2
    return best + (.25 if apart == 0 else .1 if apart == 1 else -.03 * min(apart, 8)) + (.05 if hit["format"] in ("TV", "MOVIE") else 0)


def ask(shows, short=False):
    """One request for up to eight titles."""
    parts, words = [], {}
    for i, s in enumerate(shows):
        if s["anilist"]:
            parts.append(f"a{i}:Page(perPage:1){{media(id:{int(s['anilist'])},type:ANIME){{{FIELDS}}}}}")
        else:
            words[f"s{i}"] = " ".join(re.split(r"[:,]| - ", s["name"])[0].split()[:5]) if short else s["name"]
            parts.append(f"a{i}:Page(perPage:8){{media(search:$s{i},type:ANIME){{{FIELDS}}}}}")
    head = "query(" + ",".join(f"${w}:String" for w in words) + ")" if words else "query"
    answer = json.loads(get("https://graphql.anilist.co", {"query": head + "{" + " ".join(parts) + "}", "variables": words}) or b'{"data":{}}')["data"]
    for i, s in enumerate(shows):
        hits = (answer.get(f"a{i}") or {}).get("media") or []
        best = max(hits, key=lambda h: likeness(s, h), default=None)
        yield s, best if best and (s["anilist"] or likeness(s, best) > .62) else None


def picture(url, name):
    data = get(url) if url else None
    if not data or len(data) < 1500:
        return None
    name += ".png" if data[:4] == b"\x89PNG" else ".jpg"
    (ART / name).write_bytes(data)
    return name


def again(lib, show=None):
    """Forget what was found online and look once more; the covers stay until there are new ones."""
    lib.run("update series set fetched=0" + (" where id=?" if show else ""), *([show] if show else []))
    if not show:
        lib.run("update song set cover=null where cover='' or cover like 'song-%'")


def fetch(lib):
    """fetched: 0 = nothing yet, 1 = look for new episode names, 2 = done"""
    todo = lib.rows("select * from show where fetched=0")
    failed = 0
    missed = []
    for i in range(0, len(todo), 8):
        lib.status(f"Looking for covers · {i} of {len(todo)}")
        for short in (False, True):
            group = todo[i:i + 8] if not short else [s for s in missed if s in todo[i:i + 8]]
            if not group:
                continue
            try:
                found = list(ask(group, short))
                missed += [show for show, hit in found if not hit and not short]
                with ThreadPoolExecutor(6) as pool:
                    list(pool.map(lambda x: store(lib, *x), [x for x in found if x[1]]))
            except (OSError, ValueError, KeyError) as e:
                print("lunoriyfin: AniList", e)
                failed += 1
        lib.changed()
        if failed > 3:
            return
    todo, done = lib.rows("select * from show where fetched<2"), 0

    def one(show):
        if lib.stop:
            return
        try:
            names(lib, show)
            lib.run("update series set fetched=2 where id=?", show["id"])
        except (OSError, ValueError, KeyError) as e:
            print("lunoriyfin: TVmaze", show["name"], e)
    with ThreadPoolExecutor(3) as pool:
        for _ in pool.map(one, todo):
            done += 1
            lib.status(f"Looking for episode names · {done} of {len(todo)}")
            if done % 8 == 0:
                lib.changed()


def store(lib, show, hit):
    poster = picture(hit["coverImage"]["extraLarge"], f"show-{show['id']}-poster")
    banner = picture(hit["bannerImage"], f"show-{show['id']}-banner")
    lib.run("""update series set anilist=?, about=?, genres=?, score=?, studio=?, color=?, poster=coalesce(?,poster), backdrop=coalesce(backdrop,?), year=coalesce(year,?), fetched=1 where id=?""",
            hit["id"], plain(hit["description"]), ",".join(hit["genres"][:5]), hit["averageScore"], ", ".join(n["name"] for n in hit["studios"]["nodes"][:2]),
            hit["coverImage"]["color"], poster, banner, hit["seasonYear"], show["id"])


def names(lib, show):
    if not show["imdb"]:
        return
    found = get("https://api.tvmaze.com/lookup/shows?imdb=" + urllib.parse.quote(show["imdb"]))
    if not found:
        return
    found = json.loads(found)
    base = f"https://api.tvmaze.com/shows/{found['id']}"
    for e in json.loads(get(base + "/episodes") or b"[]"):
        if not re.fullmatch(r"Episode \d+|TBA", e["name"] or "TBA"):
            lib.run("update episode set title=?, about=?, aired=? where show=? and season=? and num=?", e["name"], plain(e["summary"]), e["airdate"] or "", show["id"], e["season"], e["number"])
    wide = [i for i in json.loads(get(base + "/images") or b"[]") if i["type"] == "background"]
    if wide:   # a whole picture is nicer than AniList's narrow banner
        size = wide[0]["resolutions"].get("original") or {}
        name = picture(size.get("url"), f"show-{show['id']}-wide") if (size.get("width") or 0) >= 1200 else None
        if name:
            lib.run("update series set backdrop=? where id=?", name, show["id"])
    if not show["about"]:
        lib.run("update series set about=? where id=? and about=''", plain(found.get("summary")), show["id"])
    if not lib.one("select poster from series where id=?", show["id"])[0]:
        lib.run("update series set poster=? where id=?", picture((found.get("image") or {}).get("original"), f"show-{show['id']}-poster"), show["id"])
    time.sleep(.9)   # TVmaze allows 20 requests in 10 seconds


def clean(text):
    text = re.sub(r"[(\[][^)\]]*[)\]]", " ", text)
    return " ".join(re.sub(r"\b(slowed|sped up|nightcore|reverb|remix|edit|ost|op|ed|full)\b", " ", text, flags=re.I).split())


def same(a, b):
    a, b = (re.sub(r"\W+", " ", x.lower()).strip() for x in (clean(a), clean(b)))
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0


def anime_of(words):
    """Songs named after their series ("... OP") get the picture of the series."""
    for name in dict.fromkeys((words, re.split(r"[\s-]", words)[0] if not words.isascii() else words)):
        ask = "query($s:String){Page(perPage:5){media(search:$s,type:ANIME){title{romaji english native} synonyms coverImage{extraLarge}}}}"
        for hit in json.loads(get("https://graphql.anilist.co", {"query": ask, "variables": {"s": name}}) or b'{"data":{"Page":{"media":[]}}}')["data"]["Page"]["media"]:
            if name.lower() in [n.lower() for n in (*hit["title"].values(), *hit["synonyms"]) if n] or not name.isascii() and (hit["title"]["native"] or "").startswith(name):
                return hit["coverImage"]["extraLarge"]
    return None


def songs(lib):
    """Covers for songs whose file has none. cover '' = looked for and not found."""
    todo = lib.rows("select * from track where cover is null")
    for i, t in enumerate(todo):
        if lib.stop:
            return
        lib.status(f"Looking for song covers · {i + 1} of {len(todo)}")
        who, what = t["artist"], clean(t["title"]) or t["title"]
        name, best = "", (0, None)
        try:
            words = urllib.parse.quote(f"{who.split(',')[0]} {what}".strip())
            hits = [(h.get("artistName", ""), h.get("trackName", ""), h.get("artworkUrl100", "").replace("100x100bb", "600x600bb"), h.get("collectionName", ""))
                    for h in json.loads(get(f"https://itunes.apple.com/search?media=music&entity=song&limit=15&term={words}") or b"{}").get("results", [])]
            hits += [(h["artist"]["name"], h["title"], h["album"].get("cover_xl") or h["album"].get("cover_big"), h["album"].get("title", ""))
                     for h in json.loads(get(f"https://api.deezer.com/search?limit=15&q={words}") or b"{}").get("data", [])]
            for artist, title, url, album in hits:
                if who:
                    near = same(title, what) if max(same(artist, w) for w in [who, *who.split(",")]) > .95 else 0   # never the cover of somebody else
                else:   # the file name is all there is: both words have to fit
                    near = max(same(title, what), same(f"{artist} {title}", what), same(f"{title} {artist}", what))
                near += .04 if same(album, what) > .8 else 0   # the single rather than some compilation
                if url and near > best[0]:
                    best = (near, url)
            url = best[1] if best[0] >= (.8 if who else .96) else None if who else anime_of(what)
            name = picture(url, f"song-{t['id']}") or ""
        except (OSError, ValueError, KeyError) as e:
            print("lunoriyfin: song cover", e)
            continue
        lib.run("update song set cover=? where id=? and cover is null", name, t["id"])
