"use strict";
// Lunoriyfin in the browser. No library, no foreign server; every text goes in as text, never as HTML.
const $ = s => document.querySelector(s);
const NS = "http://www.w3.org/2000/svg";
function h(tag, attrs = {}, ...kids) {
  const [name, ...css] = tag.split("."), e = document.createElement(name || "div");
  if (css.length) e.className = css.join(" ");
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "style") e.style.cssText = v;
    else if (k in e && k !== "list") e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids.flat(3).filter(k => k !== null && k !== undefined && k !== false));
  return e;
}
function icon(name) {
  const s = document.createElementNS(NS, "svg"), u = document.createElementNS(NS, "use");
  s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true"); u.setAttribute("href", "/icons.svg#" + name); s.append(u);
  return s;
}
const round = (name, tip, act, css = "") => h("button.round" + css, {title: tip, "aria-label": tip, onclick: act}, icon(name));
const swap = (b, name) => b.querySelector("use").setAttribute("href", "/icons.svg#" + name);
const clock = s => { s = Math.max(0, Math.floor(s || 0)); const m = Math.floor(s / 60), p = n => String(n).padStart(2, "0"); return m >= 60 ? `${Math.floor(m / 60)}:${p(m % 60)}:${p(s % 60)}` : `${m}:${p(s % 60)}`; };
const span = s => { const m = Math.round((s || 0) / 60); return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; };
const place = e => e.season === 0 ? `Special ${e.num}` : `S${e.season} E${e.num}`;
const title = e => e.title || (e.season === 0 ? `Special ${e.num}` : `Episode ${e.num}`);
const size = b => b > 1e12 ? (b / 1e12).toFixed(1) + " TB" : (b / 1e9).toFixed(b < 1e10 ? 1 : 0) + " GB";
const hue = s => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 360, 7);
const ago = t => { const m = (Date.now() / 1000 - t) / 60; return !t ? "never" : m < 5 ? "now" : m < 60 ? `${Math.round(m)} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`; };

async function api(path, data, method) {
  const body = data === undefined ? undefined : data instanceof Blob ? data : JSON.stringify(data);
  const r = await fetch("/api/" + path, {method: method || (body === undefined ? "GET" : "POST"), body, headers: {"X-Lunoriyfin": "1"}, keepalive: typeof body === "string" && body.length < 9000});
  const got = await r.json().catch(() => ({}));
  if (r.status === 401 && me) { me = null; start(); }
  if (!r.ok) throw new Error(got.error || "Something went wrong");
  return got;
}
function toast(words) { document.querySelectorAll(".toast").forEach(t => t.remove()); const t = h("div.toast", {role: "status"}, words); document.body.append(t); setTimeout(() => t.remove(), 3200); }
const attempt = (f, done) => async ev => { ev?.preventDefault?.(); try { await f(ev); if (done) toast(done); } catch (e) { toast(e.message); } };

const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
const HOME = navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;   // started from the Home Screen
document.documentElement.classList.toggle("ios", IOS); document.documentElement.classList.toggle("home", HOME);
function session(meta, acts) {   // lock screen, Control Centre, headphones
  const s = navigator.mediaSession; if (!s || !window.MediaMetadata) return;
  s.metadata = meta ? new MediaMetadata(meta) : null;
  for (const k of ["play", "pause", "previoustrack", "nexttrack", "seekbackward", "seekforward", "seekto"]) try { s.setActionHandler(k, acts?.[k] || null); } catch { /* not known here */ }
}
const cover = name => name ? [{src: new URL("/art/" + name, location).href, sizes: "512x512"}] : [];
function where(a) { try { if (a.duration > 0 && isFinite(a.duration)) navigator.mediaSession?.setPositionState?.({duration: a.duration, position: Math.min(a.currentTime, a.duration), playbackRate: a.playbackRate || 1}); } catch { /* not ready */ } }
function splash() {   // iOS shows this picture while the app starts, otherwise a white page
  const r = devicePixelRatio, w = Math.min(screen.width, screen.height), t = Math.max(screen.width, screen.height), c = h("canvas", {width: w * r, height: t * r}), x = c.getContext("2d"), i = new Image();
  i.onload = () => { x.fillStyle = "#0e121c"; x.fillRect(0, 0, c.width, c.height); const s = 116 * r, l = (c.width - s) / 2, o = (c.height - s) / 2; x.beginPath(); x.roundRect ? x.roundRect(l, o, s, s, 27 * r) : x.rect(l, o, s, s); x.clip(); x.drawImage(i, l, o, s, s); document.head.append(h("link", {rel: "apple-touch-startup-image", href: c.toDataURL()})); };
  i.src = "/icon-512.png";
}
const install = () => sheet("Lunoriyfin as an app", h("ol.steps", {}, h("li", {}, "Open this page in Safari."), h("li", {}, "Tap the Share button (a square with an arrow, sometimes behind the three dots)."), h("li", {}, "Choose “Add to Home Screen”."), h("li", {}, "If you see “Open as Web App”, leave it on. Tap Add.")));
const hint = () => IOS && !HOME ? h("button.chip", {onclick: install}, icon("home"), "Get the app") : null;

let me = null, info = {}, film = null, book = null;

// ---- pictures and people
function art(name, part = 0, css = "") {
  const box = h("div.art" + css);
  if (name) { const i = h("img", {alt: "", loading: "lazy", decoding: "async", onload: () => i.classList.add("on")}); i.src = "/art/" + name; if (i.complete) i.classList.add("on"); box.append(i); }
  if (part > 0) box.append(h("div.line", {}, h("i", {style: `width:${Math.min(100, part * 100)}%`})));
  return box;
}
function moving(p) { return p.clip ? h("video", {src: "/face/" + p.clip, muted: true, loop: true, autoplay: true, playsInline: true, poster: "/face/" + p.still}) : h("img", {src: "/face/" + p.still, alt: ""}); }
const face = (p, s) => h("div.face", {style: `--s:${s}px;--h:${hue(p.name)}`}, p.avatar ? moving(p.avatar) : p.name[0].toUpperCase());
function sky(name) {
  const box = $("#sky"), old = [...box.children], src = name ? "/art/" + name : "";
  if (old.at(-1)?.dataset.src === src) return;
  if (name) { const i = h("img", {alt: "", onload: () => i.classList.add("on")}); i.dataset.src = src; i.src = src; box.append(i); }
  old.forEach(i => { i.classList.remove("on"); setTimeout(() => i.remove(), 900); });
}
function card(pic, name, sub, act, more = {}) {
  const a = art(pic, more.part); if (more.badge) a.append(h("span.badge", {}, more.badge));
  return h("button.card" + (more.wide ? ".wide" : ""), {onclick: act, title: name}, a, h("b.cut" + (more.two ? ".two" : ""), {}, name), sub && h("div.dim.small.cut", {}, sub));
}
const showCard = s => card(s.poster, s.name, String(s.year || ""), () => go("show/" + s.id), {badge: s.total && s.seen >= s.total ? icon("check") : s.seen ? s.total - s.seen : null});
const epCard = (e, s) => card(e.thumb || s?.backdrop, s ? s.name : e.sname, e.title ? `${place(e)} · ${e.title}` : place(e), () => watch(e.id), {wide: true, part: e.dur ? e.pos / e.dur : 0});
const bookCard = b => card(b.cover, b.title, b.last ? `${Math.round(b.part * 100)} % read` : b.author, () => read(b.id), {part: b.part, two: true});
const shelf = (name, cards) => cards.length ? h("section", {}, h("h2", {}, name), h("div.shelf", {}, cards)) : null;
function seg(items, chosen, act, tag = "div.seg") {
  const thumb = h("div.thumb"), box = h(tag, {}, thumb), bs = new Map();
  const move = () => { const b = bs.get(box.chosen); thumb.style.opacity = b ? 1 : 0; if (b) { thumb.style.width = b.offsetWidth + "px"; thumb.style.transform = `translateX(${b.offsetLeft}px)`; } };
  for (const [k, n] of items) { const b = h("button", {onclick: () => act(k)}, n); bs.set(k, b); box.append(b); }
  box.pick = k => { box.chosen = k; bs.forEach((b, i) => b.classList.toggle("on", i === k)); move(); };
  box.chosen = chosen; requestAnimationFrame(() => box.pick(box.chosen)); new ResizeObserver(move).observe(box);
  return box;
}

// ---- menus and dialogs
function menu(anchor, items) {
  const r = anchor.getBoundingClientRect(), m = h("div.menu", {role: "menu"}), veil = h("div.veil", {onclick: () => veil.remove()}, m);
  for (const i of items.filter(Boolean)) m.append(i instanceof Node ? i : h("button", {role: "menuitem", onclick: i[1]}, i[0], i[2] ? icon("check") : null));
  $("#over").append(veil);
  const up = r.bottom + m.offsetHeight + 14 > innerHeight, left = Math.max(12, Math.min(innerWidth - m.offsetWidth - 12, r.left + m.offsetWidth > innerWidth - 12 ? r.right - m.offsetWidth : r.left));
  m.style.left = left + "px"; m.style.top = Math.max(12, up ? r.top - m.offsetHeight - 8 : r.bottom + 8) + "px"; m.style.transformOrigin = `${r.left + r.width / 2 - left}px ${up ? "100%" : "0"}`;
  m.querySelector("button")?.focus({preventScroll: true});
}
function sheet(name, kids, act, label = "Save", css = "") {
  const close = () => veil.remove();
  const form = h("form.sheet" + css, {onsubmit: attempt(async () => { await act(new FormData(form)); close(); })}, h("h2", {}, name), kids, h("div.row", {style: "justify-content:flex-end;margin-top:6px"}, h("button.chip", {type: "button", onclick: close}, act ? "Cancel" : "Close"), act && h("button.go", {}, label)));
  const veil = h("div.veil.dark", {onpointerdown: e => e.target === veil && close()}, form);
  $("#over").append(veil); form.querySelector("input:not([type=checkbox])")?.focus();
  return close;
}
const field = (label, name, value = "", type = "text", more = {}) => h("label", {}, label, h("input.field", {name, value, type, ...more}));
const check = (label, name, on, more = {}) => h("label.check", {}, h("input", {type: "checkbox", name, checked: on, ...more}), label);
const sure = (words, act) => sheet(words, [], act, "Yes, delete");

// ---- pages
const PAGES = {
  async home() {
    const d = await api("home"), first = d.going[0], s = first?.show || d.hero, e = first?.ep || d.heroEp;
    if (!s) return h("div", {style: "text-align:center;padding:18vh 0"}, h("h1", {}, "Nothing here yet"), h("p.dim", {}, me.role === "admin" ? "Add a library in the dashboard." : "An administrator has to share a library with you."));
    sky(s.backdrop || s.poster);
    const most = Math.max(1800, ...d.week.map(x => x[1])), total = d.week.reduce((a, x) => a + x[1], 0);
    return h("div", {}, h("div.hero", {}, h("img", {src: "/art/" + (s.backdrop || s.poster), alt: ""}), h("div", {}, h("h1", {}, s.name), h("div.row", {}, h("button.go", {onclick: () => watch(e.id)}, icon("play"), `${e.pos ? "Resume" : "Play"} ${place(e)}`), h("button.chip", {onclick: () => go("show/" + s.id)}, "Details")))),
      shelf("Continue watching", d.going.map(x => epCard(x.ep, x.show))),
      h("section.glass.dash", {}, h("div", {}, h("div.grow", {}, h("b", {}, span(total)), h("span.dim.small", {}, "Watched this week")), h("div.week", {}, d.week.map(x => h("div", {title: span(x[1])}, h("i", {style: `height:${x[1] / most * 100}%`}))))),
        h("div", {}, h("div", {}, h("b.num", {}, `${d.seen} of ${d.episodes}`), h("span.dim.small", {}, "Episodes watched"))), h("button", {onclick: () => go("music")}, icon("note"), h("div", {}, h("b", {}, "Music"), h("span.dim.small", {}, "Songs and playlists")))),
      shelf("Favourites", d.favs.map(showCard)), shelf("Recently added", d.new.map(showCard)), shelf("Continue reading", d.books.map(bookCard)));
  },
  async shows() {
    const sort = me.wishes.sort || "name", d = await api(`shows?sort=${sort}&genre=${encodeURIComponent(PAGES.genre || "")}`), names = {name: "Name", new: "Recently added", score: "Rating", year: "Year"};
    return h("div", {}, h("div.row", {style: "flex-wrap:wrap"}, h("h1", {}, "Anime"), h("span.dim.num.grow", {style: "padding-top:12px"}, d.shows.length),
      h("button.chip", {onclick: () => { const f = d.shows.filter(s => !s.seen && !s.last); f.length && go("show/" + f[Math.floor(Math.random() * f.length)].id); }}, icon("shuffle"), "Surprise me"),
      h("button.chip", {onclick: e => menu(e.currentTarget, [["All genres", () => { PAGES.genre = ""; show(); }, !PAGES.genre], ...d.genres.map(g => [g, () => { PAGES.genre = g; show(); }, g === PAGES.genre])])}, icon("tag"), PAGES.genre || "All genres"),
      h("button.chip", {onclick: e => menu(e.currentTarget, Object.entries(names).map(([k, n]) => [n, () => wish("sort", k).then(show), k === sort]))}, icon("sort"), names[sort])), h("div.grid", {}, d.shows.map(showCard)));
  },
  async show(id) {
    const d = await api("show/" + id), s = d.show, next = d.episodes.find(e => e.id === d.next), seasons = [...new Set(d.episodes.map(e => e.season))], body = h("div", {style: "margin-top:12px"});
    sky(s.backdrop || s.poster);
    const first = PAGES.season?.[id] ?? next?.season ?? seasons[0];
    const fill = n => { (PAGES.season ||= {})[id] = n; tabs.pick(n); body.replaceChildren(...d.episodes.filter(e => e.season === n).map(e => {
      const t = h("button.tick" + (e.seen ? ".on" : ""), {title: "Watched", onclick: attempt(async ev => { ev.stopPropagation(); await api("mark", {ids: [e.id], seen: !e.seen}); e.seen = +!e.seen; t.classList.toggle("on", !!e.seen); })}, icon("check"));
      return h("div.ep", {onclick: () => watch(e.id), title: e.about}, art(e.thumb, e.dur ? e.pos / e.dur : 0), h("div.grow", {}, h("b.cut", {style: "display:block" + (e.seen ? ";opacity:.62" : "")}, e.title ? `${e.num}  ${e.title}` : title(e)), h("div.dim.small", {}, [e.pos ? span(e.dur - e.pos) + " left" : span(e.dur), e.lang].filter(Boolean).join(" · "))), t);
    })); };
    const tabs = seg(seasons.map(n => [n, n ? `Season ${n}` : "Specials"]), first, fill), heart = round(s.fav ? "heart" : "heart-off", "Favourite", attempt(async () => { await api("like/" + s.id, {}); s.fav = +!s.fav; swap(heart, s.fav ? "heart" : "heart-off"); }));
    const all = s.seen >= s.total;
    const page = h("div", {}, h("div.about", {}, art(s.poster), h("div.grow", {style: "display:grid;gap:10px"}, h("h1", {}, s.name), h("div.dim", {}, [s.year, s.score && `★ ${(s.score / 10).toFixed(1)}`, s.genres.replaceAll(",", ", ")].filter(Boolean).join(" · ")),
      h("div.row", {}, h("button.go", {onclick: () => watch((next || d.episodes[0]).id)}, icon("play"), next ? `${next.pos ? "Resume" : "Play"} ${place(next)}` : "Play again"), heart, round("more", "More", e => menu(e.currentTarget, [[all ? "Mark all as unwatched" : "Mark all as watched", attempt(async () => { await api("mark", {ids: d.episodes.map(x => x.id), seen: !all}); show(); })],
        me.role === "admin" && ["Refresh cover and texts", attempt(() => api("admin/refresh", {what: "meta", show: s.id}), "Looking for new data")]]))), h("p.story", {onclick: e => e.currentTarget.classList.toggle("all")}, s.about))),
      h("div.row", {style: "margin-top:26px"}, seasons.length > 1 ? tabs : h("h2", {}, "Episodes"), h("span.dim.small.grow", {style: "text-align:right"}, `${s.seen || 0} of ${s.total} watched`)), body);
    fill(first);
    return page;
  },
  async music() {
    const d = await api("music"); sound.lists = d.playlists; sound.all = d.tracks;
    const list = h("div", {style: "margin-top:10px"}), folders = [...new Set(d.tracks.map(t => t.folder))], fill = f => { PAGES.folder = f; tabs.pick(f); const g = d.tracks.filter(t => !f || t.folder === f); list.replaceChildren(...g.map(t => songRow(t, g))); };
    const tabs = seg([["", "All"], ...folders.map(f => [f, f])], PAGES.folder || "", fill);
    const page = h("div", {}, h("div.row", {style: "flex-wrap:wrap"}, h("h1.grow", {}, "Music"), h("button.chip", {onclick: () => newList([])}, icon("list"), "New playlist"), h("button.chip", {onclick: () => d.tracks.length && sound.play(d.tracks, d.tracks[Math.floor(Math.random() * d.tracks.length)], true)}, icon("shuffle"), "Shuffle all")),
      d.playlists.length ? h("section", {}, h("h2", {}, "Playlists"), h("div.lists", {}, d.playlists.map(p => { const c = card(p.cover, p.name, `${p.total} songs${p.mine ? "" : " · " + (p.owner || "")}`, () => go("playlist/" + p.id)); return c; }))) : null, h("section", {}, h("div.row", {}, h("h2.grow", {}, "Songs"), tabs), list));
    fill(folders.includes(PAGES.folder) ? PAGES.folder : "");
    return page;
  },
  async playlist(id) {
    const d = await api("playlist/" + id), p = d.playlist, change = (o, w) => attempt(async () => { await api("playlist/" + id, o); o.delete ? go("music") : show(); }, w);
    return h("div", {}, h("div.about", {}, art(p.cover, 0, ""), h("div.grow", {style: "display:grid;gap:10px"}, h("h1", {}, p.name), h("div.dim", {}, `${p.total} songs · ${span(p.dur)}${p.shared ? " · shared" : ""}`), h("div.row", {}, h("button.go", {disabled: !d.tracks.length, onclick: () => sound.play(d.tracks, d.tracks[0], false)}, icon("play"), "Play"),
      h("button.chip", {disabled: !d.tracks.length, onclick: () => sound.play(d.tracks, d.tracks[Math.floor(Math.random() * d.tracks.length)], true)}, icon("shuffle"), "Shuffle"), p.mine ? round("more", "More", e => menu(e.currentTarget, [["Rename", () => sheet("Rename playlist", field("Name", "name", p.name), async f => { await api("playlist/" + id, {name: f.get("name")}); show(); })],
        [p.shared ? "Stop sharing" : "Share with everyone", change({shared: !p.shared})], ["Delete", () => sure(`Delete “${p.name}”?`, async () => { await api("playlist/" + id, {delete: true}); go("music"); })]])) : null))),
      h("div", {style: "margin-top:20px"}, d.tracks.map(t => songRow(t, d.tracks, p.mine ? ["Remove from playlist", change({take: t.id})] : null))));
  },
  async books() { const d = await api("books"); return h("div", {}, h("h1", {}, "Books"), h("div.grid", {}, d.books.map(bookCard))); },
  async search(q) {
    const d = await api("search?q=" + encodeURIComponent(q)), none = !d.shows.length && !d.eps.length && !d.tracks.length && !d.books.length;
    return h("div", {}, none && h("div", {style: "text-align:center;padding:18vh 0"}, h("h1", {}, "Nothing found"), h("p.dim", {}, "Try fewer letters or another word.")), shelf("Anime", d.shows.map(showCard)), shelf("Episodes", d.eps.map(e => epCard(e))), d.tracks.length ? h("section", {}, h("h2", {}, "Music"), d.tracks.map(t => songRow(t, d.tracks))) : null, shelf("Books", d.books.map(bookCard)));
  },
  async profile() {
    const pick = kind => () => { const i = h("input", {type: "file", accept: "image/png,image/jpeg,image/webp,image/gif,video/mp4,video/webm", onchange: attempt(async () => { if (!i.files[0]) return; toast("Uploading…"); await api("picture/" + kind, i.files[0], "PUT"); await again(); }, "Saved")}); i.click(); };
    const again = async () => { const s = await api("state"); me = s.me; frame(); show(); };
    const f = h("form.glass", {onsubmit: attempt(async () => { const d = new FormData(f); await api("profile", {name: d.get("name"), bio: d.get("bio")}); await again(); }, "Saved")}, h("h2", {}, "About you"), field("Name", "name", me.name, "text", {maxLength: 32}), field("A few words", "bio", me.bio, "text", {maxLength: 200}), h("button.chip", {}, "Save"));
    const p = h("form.glass", {onsubmit: attempt(async () => { const d = new FormData(p); if (d.get("password") !== d.get("twice")) throw new Error("The new passwords are not the same"); await api("profile", {old: d.get("old"), password: d.get("password")}); p.reset(); }, "Password changed")}, h("h2", {}, "Password"), field("Current password", "old", "", "password", {autocomplete: "current-password"}), field("New password", "password", "", "password", {autocomplete: "new-password"}), field("New password again", "twice", "", "password", {autocomplete: "new-password"}), h("button.chip", {}, "Change password"));
    const w = (l, k) => check(l, k, me.wishes[k], {onchange: e => wish(k, e.target.checked)});
    return h("div", {}, h("div.banner", {style: `--h:${hue(me.name)}`}, me.banner ? moving(me.banner) : null), h("div.who", {}, face(me, 120), h("div.grow", {style: "padding-bottom:8px"}, h("h1", {}, me.name), h("div.dim", {}, me.bio || (me.role === "admin" ? "Administrator" : "User")))),
      h("div.row", {style: "margin-bottom:20px;flex-wrap:wrap"}, h("button.chip", {onclick: pick("avatar")}, "Change picture"), h("button.chip", {onclick: pick("banner")}, "Change banner"), (me.avatar || me.banner) && h("button.chip", {onclick: attempt(async () => { for (const k of ["avatar", "banner"]) await api("picture/" + k, new Blob([]), "PUT"); await again(); })}, "Remove pictures"), h("span.dim.small", {}, "PNG, JPG, WEBP, GIF, MP4 or WEBM, up to 60 MB")),
      h("div.cards", {}, f, p, h("div.glass", {}, h("h2", {}, "Playback"), w("Play the next episode by itself", "autoplay"), w("Skip openings and endings by itself", "autoskip"))));
  },
  async dashboard() {
    const d = await api("admin"), refresh = what => attempt(async () => { await api("admin/refresh", {what}); setTimeout(show, 800); }, what === "meta" ? "Looking for covers and texts again" : "Looking for new files");
    clearTimeout(PAGES.timer); PAGES.timer = setTimeout(() => location.hash === "#dashboard" && !$("#over").children.length && !film && show(true), d.status ? 3000 : 20000);
    return h("div", {}, h("div.row", {style: "flex-wrap:wrap"}, h("h1.grow", {}, "Dashboard"), d.status && h("span.dim.small", {}, d.status), h("button.chip", {onclick: refresh("files")}, "Look for new files"), h("button.chip", {onclick: refresh("meta")}, "Refresh metadata")),
      h("section.glass.dash.facts", {}, Object.entries(d.counts).map(([k, v]) => h("div", {}, h("div", {}, h("b.num", {}, v), h("span.dim.small", {}, k)))), h("div", {}, h("div", {}, h("b", {}, size(d.free)), h("span.dim.small", {}, "Free space"))), h("div", {}, h("div", {}, h("b", {}, span(d.up)), h("span.dim.small", {}, "Server running")))),
      h("section", {}, h("div.row", {style: "margin-bottom:10px"}, h("h2.grow", {}, "People"), h("button.chip", {onclick: () => editUser(null, d)}, "Add person")), h("div.glass", {}, d.users.map(u => h("div.item", {}, face(u, 44), h("div.grow", {}, h("b", {}, u.name), h("div.dim.small.cut", {}, u.watching ? `Watching ${u.watching} · ${u.devices[0] || ""}` : `Last here ${ago(u.seen)} · ${span(u.secs)} watched`)), h("span.role" + (u.role === "admin" ? ".admin" : ""), {}, u.role === "admin" ? "Administrator" : "User"), round("more", "Edit", () => editUser(u, d)))))),
      h("section", {}, h("div.row", {style: "margin-bottom:10px"}, h("h2.grow", {}, "Libraries"), h("button.chip", {onclick: () => editLib(null, d)}, "Add library")), h("div.glass", {}, d.libraries.map(l => h("div.item", {}, icon({video: "film", music: "note", books: "book"}[l.kind]), h("div.grow", {}, h("b", {}, l.name), h("div.dim.small.cut", {}, l.there ? `${l.count} ${{video: "series", music: "songs", books: "books"}[l.kind]} · ${l.path}` : `Folder not found · ${l.path}`)), h("span.role", {}, l.everyone ? "Everyone" : l.users.length ? `${l.users.length} people` : "Administrators"), round("more", "Edit", () => editLib(l, d)))))),
      h("section.glass", {style: "padding:18px 20px;display:grid;gap:13px"}, h("h2", {}, "Server"), check("Find covers and texts online", "online", d.online, {onchange: attempt(e => api("admin/server", {online: e.target.checked}))}), h("div.dim.small", {}, `${d.missing} series without cover or text · ${size(d.cache)} of films prepared for browsers`), h("div", {}, h("button.chip", {onclick: () => sheet("Name of this server", field("Name", "name", d.server), async f => { await api("admin/server", {name: f.get("name")}); show(); })}, `Name: ${d.server}`))));
  },
};
function editUser(u, d) {
  const close = sheet(u ? u.name : "Add person", [field("Name", "name", u?.name || "", "text", {maxLength: 32, required: true, autocomplete: "off"}), field(u ? "New password (empty: stays)" : "Password", "password", "", "password", {required: !u, autocomplete: "new-password"}),
    h("label", {}, "Role", h("select.field", {name: "role"}, h("option", {value: "user", selected: u?.role !== "admin"}, "User"), h("option", {value: "admin", selected: u?.role === "admin"}, "Administrator"))),
    d.libraries.some(l => !l.everyone) && h("div", {style: "display:grid;gap:10px"}, h("div.dim.small", {}, "May also see"), d.libraries.filter(l => !l.everyone).map(l => check(l.name, "lib", u?.libs.includes(l.id), {value: l.id}))),
    u && u.id !== me.id && h("div", {}, h("button.chip.bad", {type: "button", onclick: () => { close(); sure(`Delete ${u.name} with everything they watched?`, async () => { await api("admin/user/" + u.id, {delete: true}); show(); }); }}, "Delete person"))],
  async f => { await api("admin/user" + (u ? "/" + u.id : ""), {name: f.get("name"), password: f.get("password"), role: f.get("role"), libs: f.getAll("lib").map(Number)}); if (u?.id === me.id) { const s = await api("state"); me = s.me; if (!me) return start(); } show(); });
}
function editLib(l, d) {
  const path = field("Folder on the server", "path", l?.path || "/srv/media", "text", {required: true}), people = h("div", {style: "display:grid;gap:10px"}), hide = e => { people.style.display = e ? "none" : "grid"; };
  people.append(h("div.dim.small", {}, "Who may see it (administrators always)"), ...d.users.filter(u => u.role !== "admin").map(u => check(u.name, "user", l?.users.includes(u.id), {value: u.id}))); hide(l ? l.everyone : true);
  const browse = async (at, box) => { try { const f = await api("admin/folders?path=" + encodeURIComponent(at)); path.querySelector("input").value = f.path; box.replaceChildren(f.path !== "/" ? h("button.chip", {type: "button", onclick: () => browse(f.parent, box)}, icon("left"), "Up") : "", ...f.folders.slice(0, 60).map(n => h("button.chip", {type: "button", onclick: () => browse((f.path === "/" ? "" : f.path) + "/" + n, box)}, n))); } catch (e) { toast(e.message); } };
  const box = h("div.row", {style: "flex-wrap:wrap;max-height:150px;overflow:auto"}, h("button.chip", {type: "button", onclick: () => browse(path.querySelector("input").value || "/", box)}, "Browse folders"));
  const close = sheet(l ? l.name : "Add library", [field("Name", "name", l?.name || "", "text", {required: true, maxLength: 60}), h("label", {}, "What is inside", h("select.field", {name: "kind", disabled: !!l}, [["video", "Series and films"], ["music", "Music"], ["books", "Books"]].map(([k, n]) => h("option", {value: k, selected: l?.kind === k}, n)))), path, box,
    check("Everyone may see it", "everyone", l ? !!l.everyone : true, {onchange: e => hide(e.target.checked)}), people, l && h("div", {}, h("button.chip.bad", {type: "button", onclick: () => { close(); sure(`Remove “${l.name}”? The files stay where they are.`, async () => { await api("admin/library/" + l.id, {delete: true}); show(); }); }}, "Remove library"))],
  async f => { await api("admin/library" + (l ? "/" + l.id : ""), {name: f.get("name"), kind: l?.kind || f.get("kind"), path: f.get("path"), everyone: !!f.get("everyone"), users: f.getAll("user").map(Number)}); show(); }, "Save", ".big");
}
const wish = (k, v) => { me.wishes[k] = v; return api("wish", {[k]: v}).catch(e => toast(e.message)); };

// ---- music
function songRow(t, group, extra) {
  const row = h("div.song", {onclick: () => sound.play(group, t)}, art(t.cover), h("div.grow", {}, h("b.cut", {style: "display:block"}, t.title), h("div.dim.small.cut", {}, t.artist || t.folder)), h("span.dim.small.num", {}, clock(t.dur)),
    round("more", "More", async e => { e.stopPropagation(); const b = e.currentTarget; menu(b, [...await listItems(t), extra]); }));
  row.dataset.track = t.id; if (sound.track?.id === t.id) row.classList.add("on");
  return row;
}
const listItems = async t => [...(await api("music")).playlists.filter(p => p.mine).map(p => [`Add to ${p.name}`, attempt(() => api("playlist/" + p.id, {add: [t.id]}), "Added")]), ["New playlist…", () => newList([t.id])]];
const newList = tracks => sheet("New playlist", field("Name", "name", "", "text", {required: true, maxLength: 80}), async f => { const r = await api("playlist", {name: f.get("name"), tracks}); go("playlist/" + r.id); }, "Create");
const sound = {
  a: new Audio(), queue: [], order: [], at: 0, track: null, mixed: false, again: false, spent: 0, last: 0, pend: null,
  play(group, t, mixed = this.mixed) { this.order = [...group]; this.mixed = mixed; this.queue = mixed ? this.mix(group, t) : [...group]; this.go(this.queue.findIndex(x => x.id === t.id)); },
  mix(g, t) { const r = g.filter(x => x.id !== t.id); for (let i = r.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [r[i], r[j]] = [r[j], r[i]]; } return [t, ...r]; },
  go(i, pos = 0, run = true) { if (!this.queue.length) return; this.at = (i + this.queue.length) % this.queue.length; const t = this.track = this.queue[this.at]; this.pend = pos || null; this.a.src = "/song/" + t.id; this.draw(); if (run) { this.a.play().catch(() => {}); api("heard/" + t.id, {begin: true}).catch(() => {}); } this.keep(); },
  keep() { if (this.track) wish("queue", {tracks: this.queue.slice(0, 500).map(t => t.id), id: this.track.id, pos: Math.floor(this.pend ?? (this.a.currentTime || 0))}); },
  async back() { const q = me.wishes.queue; if (!q?.tracks?.length) return; const all = new Map((await api("music")).tracks.map(t => [t.id, t])), g = q.tracks.map(i => all.get(i)).filter(Boolean), i = g.findIndex(t => t.id === q.id); if (i >= 0) { this.queue = this.order = g; this.go(i, q.pos, false); } },
  stop() { this.a.pause(); this.a.removeAttribute("src"); this.track = null; this.queue = []; $(".island")?.remove(); $(".now")?.remove(); session(null); wish("queue", null); this.mark(); },
  mark() { document.querySelectorAll(".song").forEach(r => r.classList.toggle("on", +r.dataset.track === this.track?.id)); },
  draw() {
    const t = this.track; this.mark(); $(".island")?.remove();
    const prev = () => this.a.currentTime > 5 ? this.seek(0) : this.go(this.at - 1), next = () => this.go(this.at + 1);
    document.body.append(h("div.island", {}, h("button.open", {onclick: () => this.full(), "aria-label": "Show what is playing"}, art(t.cover)), h("div.names", {onclick: () => this.full()}, h("b.cut", {style: "display:block"}, t.title), h("div.dim.small.cut", {}, t.artist || t.folder)), round("prev", "Previous song", prev), this.knob(), round("next", "Next song", next), this.line(),
      round("more", "Shuffle, repeat, stop", e => menu(e.currentTarget, [["Shuffle", () => this.shuffle(), this.mixed], ["Repeat this song", () => { this.again = !this.again; }, this.again], ["Stop", () => this.stop()]]))));
    if ($(".now")) this.full(true);
    session({title: t.title, artist: t.artist, album: t.album || t.folder, artwork: cover(t.cover)}, {play: () => this.a.play(), pause: () => this.a.pause(), previoustrack: prev, nexttrack: next, seekto: e => this.seek(e.seekTime)});
  },
  shuffle() { const t = this.track; this.mixed = !this.mixed; this.queue = this.mixed ? this.mix(this.order, t) : [...this.order]; this.at = this.queue.findIndex(x => x.id === t.id); },
  seek(p) { if (this.a.readyState) this.a.currentTime = p; else this.pend = p; this.bars(p); },
  knob() { return round(this.a.paused ? "play" : "pause", "Play or pause", () => this.a.paused ? this.a.play().catch(() => toast("This song cannot be played")) : this.a.pause(), ".main.knob"); },
  line() { const b = h("input.songbar", {type: "range", min: 0, max: Math.floor(this.track.dur) || 1, value: 0, "aria-label": "Position", oninput: e => this.seek(+e.target.value)}); fillBar(b, this.pend ?? this.a.currentTime ?? 0); return b; },
  bars(p) { document.querySelectorAll(".songbar").forEach(b => { if (!b.matches(":active")) fillBar(b, p); }); const n = $(".now .times"); if (n && this.track) { n.children[0].textContent = clock(p); n.children[1].textContent = "-" + clock(this.track.dur - p); } },
  full(same) {   // the whole screen for one song
    const t = this.track, shut = () => { box.classList.add("gone"); setTimeout(() => box.remove(), 300); }, flag = (n, tip, k, f) => { const b = round(n, tip, () => { f(); b.classList.toggle("lit", this[k]); }, this[k] ? ".lit" : ""); return b; };
    const box = h("div.now" + (same ? ".same" : ""), {role: "dialog", "aria-label": "Now playing"}, h("div.row", {}, round("down", "Close", shut), h("div.grow"), round("more", "Add to playlist", async e => { const b = e.currentTarget; menu(b, await listItems(t)); })), art(t.cover, 0, ".big"), h("div", {}, h("h2.cut", {}, t.title), h("div.dim.cut", {}, t.artist || t.folder)),
      h("div", {}, this.line(), h("div.times.row.small.dim.num", {}, h("span"), h("span"))), h("div.row.keys", {}, flag("shuffle", "Shuffle", "mixed", () => this.shuffle()), round("prev", "Previous song", () => this.a.currentTime > 5 ? this.seek(0) : this.go(this.at - 1)), this.knob(), round("next", "Next song", () => this.go(this.at + 1)), flag("repeat", "Repeat this song", "again", () => { this.again = !this.again; })));
    pull(box, shut); const old = $(".now"); old ? old.replaceWith(box) : document.body.append(box); this.bars(this.pend ?? this.a.currentTime ?? 0);
  },
};
sound.a.addEventListener("loadedmetadata", () => { if (sound.pend !== null) { sound.a.currentTime = sound.pend; sound.pend = null; } });
sound.a.addEventListener("ended", () => sound.again ? sound.go(sound.at) : sound.go(sound.at + 1));
for (const k of ["play", "pause"]) sound.a.addEventListener(k, () => { document.querySelectorAll(".knob").forEach(b => swap(b, sound.a.paused ? "play" : "pause")); where(sound.a); if (k === "pause") sound.keep(); });
sound.a.addEventListener("timeupdate", () => { const p = sound.a.currentTime, d = p - sound.last; sound.last = p; if (d > 0 && d < 2) sound.spent += d; if (sound.pend === null) sound.bars(p); if (sound.spent > 30 && sound.track) { api("heard/" + sound.track.id, {spent: sound.spent}).catch(() => {}); sound.spent = 0; sound.keep(); } });
function pull(box, act) {   // a finger that pulls it down closes it
  let y = null, d = 0; box.addEventListener("touchstart", e => { y = e.touches.length === 1 && !e.target.closest("input, .keys") ? e.touches[0].clientY : null; d = 0; box.style.transition = "none"; }, {passive: true});
  box.addEventListener("touchmove", e => { if (y !== null) { d = Math.max(0, e.touches[0].clientY - y); box.style.transform = `translateY(${d}px)`; } }, {passive: true});
  const end = () => { box.style.transition = ""; box.style.transform = ""; if (y !== null && d > 110) act(); y = null; }; box.addEventListener("touchend", end); box.addEventListener("touchcancel", end);
}
const fillBar = (b, v) => { b.value = v; b.style.setProperty("--p", (b.max > 0 ? v / b.max * 100 : 0) + "%"); };

// ---- film
async function watch(id) {
  if (film) return; film = true; sound.a.pause();
  let d, spent = 0, last = 0, saved = 0, timer = 0, skipped = new Set(), kind = null, over = false;
  const v = h("video", {playsInline: true, preload: "auto"}); v.load();   // within the tap: afterwards iOS lets it play with sound
  const wait = h("div.wait"), name = h("div"), now = h("span.num.small", {}, "0:00"), left = h("span.num.small"), bar = h("input", {type: "range", min: 0, max: 1, step: "any", "aria-label": "Position", oninput: e => { v.currentTime = +e.target.value; }});
  const loud = h("input.volume", {type: "range", min: 0, max: 100, value: me.wishes.volume ?? 100, "aria-label": "Volume", style: "max-width:100px", oninput: e => { v.volume = e.target.value / 100; fillBar(loud, e.target.value); }, onchange: e => wish("volume", +e.target.value)});
  const b = round("pause", "Play or pause", () => toggle(), ".main"), skip = h("button.skip", {style: "display:none", onclick: () => jump()}), next = round("next", "Next episode", () => d.after && load(d.after.id)), full = () => document.fullscreenElement ? document.exitFullscreen() : box.requestFullscreen ? box.requestFullscreen() : v.webkitEnterFullscreen?.();
  const tune = round("tracks", "Speed and picture", e => menu(e.currentTarget, [v.webkitSupportsPresentationMode?.("picture-in-picture") && ["Picture in picture", () => v.webkitSetPresentationMode("picture-in-picture")], ...[.75, 1, 1.25, 1.5, 2].map(s => [s + "×", () => { v.playbackRate = s; }, v.playbackRate === s])]));
  const box = h("div.film", {onpointermove: e => e.pointerType === "mouse" && awake(), tabIndex: -1}, v, wait, h("div.topline", {}, round("left", "Back", () => history.back()), name), skip,
    h("div.controls", {onpointerenter: () => { over = true; }, onpointerleave: () => { over = false; }}, h("div.row", {}, now, bar, left), h("div.mid", {}, h("div.row.volume", {}, icon("sound"), loud), h("div.row", {}, round("back10", "10 seconds back", () => { v.currentTime -= 10; }), b, round("on10", "10 seconds on", () => { v.currentTime += 10; }), next), h("div.row", {}, tune, round("full", "Full screen", full)))));
  const awake = () => { box.classList.remove("still"); clearTimeout(timer); timer = setTimeout(() => { if (!v.paused && !over && !$("#over").children.length) box.classList.add("still"); }, 2600); };
  const toggle = () => v.paused ? v.play() : v.pause();
  const store = () => { if (d && v.currentTime > 0 && v.duration) { api("progress", {ep: d.ep.id, pos: v.currentTime, dur: v.duration, spent}).catch(() => {}); spent = 0; saved = v.currentTime; } };
  const jump = () => { if (kind === "intro") v.currentTime = d.ep.intro_b; else if (d.after) { api("progress", {ep: d.ep.id, pos: d.ep.dur, dur: d.ep.dur, spent}).catch(() => {}); spent = 0; load(d.after.id, true); } };
  async function load(i, quiet) {
    if (!quiet) store(); wait.style.display = "";
    try {
      d = await api("ep/" + i); if (!film) return;
      name.replaceChildren(h("b", {}, d.show.name), h("div.dim.small", {}, place(d.ep) + (d.ep.title ? " · " + d.ep.title : ""))); next.style.visibility = d.after ? "" : "hidden"; kind = null; skipped = new Set(); skip.style.display = "none";
      await api("ready/" + i, {}); if (!film) return;
      v.src = "/film/" + i; v.volume = (me.wishes.volume ?? 100) / 100; fillBar(loud, me.wishes.volume ?? 100);
      if (d.ep.pos > 15 && d.ep.pos < d.ep.dur * .95) v.addEventListener("loadedmetadata", () => { v.currentTime = d.ep.pos; }, {once: true});
      session({title: title(d.ep), artist: d.show.name, artwork: cover(d.show.poster)}, {play: () => v.play(), pause: () => v.pause(), seekbackward: () => { v.currentTime -= 10; }, seekforward: () => { v.currentTime += 10; }, seekto: e => { v.currentTime = e.seekTime; }, nexttrack: d.after && (() => load(d.after.id))});
      await v.play().catch(e => { if (e.name === "NotSupportedError") throw new Error("This browser cannot play this film"); if (e.name === "NotAllowedError") { wait.style.display = "none"; swap(b, "play"); awake(); } });
      if (d.after) api("ready/" + d.after.id, {}).catch(() => {});
      if (d.ep.intro_a === null && !d.ep.outro_a) setTimeout(async () => { if (film && d.ep.id === i) { const n = await api("ep/" + i).catch(() => null); if (n && d.ep.id === i) Object.assign(d.ep, {intro_a: n.ep.intro_a, intro_b: n.ep.intro_b, outro_a: n.ep.outro_a}); } }, 7000);
    } catch (e) { toast(e.message); close(); }
  }
  v.ontimeupdate = () => {
    const p = v.currentTime, e = d.ep, step = p - last; last = p; if (step > 0 && step < 2) spent += step;
    if (!bar.matches(":active")) { bar.max = v.duration || 1; fillBar(bar, p); } now.textContent = clock(p); left.textContent = "-" + clock(v.duration - p);
    if (Math.abs(p - saved) > 10) store();
    const k = e.intro_a !== null && p >= e.intro_a && p < e.intro_b - 3 ? "intro" : d.after && v.duration > 60 && p >= (e.outro_a || v.duration - 20) ? "outro" : null;
    if (k !== kind) { kind = k; skip.style.display = k ? "" : "none"; skip.textContent = k === "intro" ? "Skip opening" : "Next episode"; }
    if (k && me.wishes.autoskip && !skipped.has(k) && (k === "intro" || e.outro_a)) { skipped.add(k); jump(); }
  };
  v.onplay = v.onpause = () => { swap(b, v.paused ? "play" : "pause"); awake(); where(v); if (v.paused) store(); }; v.onwaiting = () => { wait.style.display = ""; }; v.onplaying = () => { wait.style.display = "none"; };
  let tapped = 0;
  v.onclick = e => {
    if (matchMedia("(hover: hover)").matches) return toggle();
    const side = e.clientX / innerWidth, again = Date.now() - tapped < 320; tapped = Date.now();
    if (again && Math.abs(side - .5) > .16) { const step = side > .5 ? 10 : -10; v.currentTime += step; toast(step > 0 ? "10 seconds on" : "10 seconds back"); return awake(); }
    if (box.classList.contains("still")) awake(); else box.classList.add("still");
  }; v.ondblclick = () => matchMedia("(hover: hover)").matches && full();
  v.onended = () => { store(); if (d.after && me.wishes.autoplay) load(d.after.id, true); else history.back(); };
  v.onerror = () => { if (film && v.src) { toast("This browser cannot play this film"); close(); } };
  const keys = e => { if ($("#over").children.length) return; const k = e.key.toLowerCase(), f = {" ": toggle, k: toggle, arrowleft: () => { v.currentTime -= 5; }, arrowright: () => { v.currentTime += 5; }, j: () => { v.currentTime -= 10; }, l: () => { v.currentTime += 10; }, f: full, m: () => { v.muted = !v.muted; }, n: () => d.after && load(d.after.id), s: () => kind && jump(), escape: () => document.fullscreenElement || history.back()}[k]; if (f && !e.ctrlKey && !e.metaKey) { e.preventDefault(); f(); awake(); } };
  function close(fromHistory) { if (!film) return; store(); film = null; removeEventListener("keydown", keys); clearTimeout(timer); if (document.fullscreenElement) document.exitFullscreen(); v.onerror = null; v.pause(); v.removeAttribute("src"); v.load(); box.remove(); session(null); if (sound.track) sound.draw(); fromHistory ? show(true) : history.back(); }
  film = {close, store}; addEventListener("keydown", keys); document.body.append(box); history.pushState({film: true}, ""); awake(); load(id, true);
}
// ---- books
async function read(id) {
  if (book) return; let d; try { d = await api("book/" + id); } catch (e) { return toast(e.message); }
  const total = d.sizes.reduce((a, x) => a + x, 0) || 1, f = h("iframe", {title: d.book.title, sandbox: "allow-same-origin"}), where = h("div.dim.small.num"); let c = Math.min(d.book.chapter, d.chapters.length - 1), want = d.book.place, since = Date.now();
  const at = () => { const e = f.contentDocument?.scrollingElement; return e ? Math.min(1, e.scrollTop / Math.max(1, e.scrollHeight - e.clientHeight)) : 0; }, part = p => (d.sizes.slice(0, c).reduce((a, x) => a + x, 0) + d.sizes[c] * p) / total;
  const store = () => { const p = at(); where.textContent = `${Math.round(part(p) * 100)} % · Section ${c + 1} of ${d.chapters.length}`; api("reading/" + id, {chapter: c, place: p, part: part(p), spent: Math.min(20, (Date.now() - since) / 1000)}).catch(() => {}); since = Date.now(); };
  const open = () => { const to = `/book/${id}/${d.chapters[c]}`; f.contentWindow ? f.contentWindow.location.replace(to) : f.src = to; }, turn = n => { if (d.chapters[c + n] !== undefined) { c += n; want = 0; open(); } };
  const keys = e => { const g = {ArrowRight: () => turn(1), ArrowLeft: () => turn(-1), Escape: () => history.back()}[e.key]; if (g) { e.preventDefault(); g(); } };
  f.onload = () => { const doc = f.contentDocument; if (!doc?.body) return; const name = decodeURI(f.contentWindow.location.pathname).split("/").slice(3).join("/"), i = d.chapters.map(decodeURIComponent).indexOf(name); if (i >= 0) c = i; if (want) { const e = doc.scrollingElement; e.scrollTop = want * (e.scrollHeight - e.clientHeight); want = 0; } doc.addEventListener("keydown", keys); store(); };
  const timer = setInterval(() => !document.hidden && store(), 6000), box = h("div.book", {}, h("div.row", {style: "padding:10px 16px"}, round("left", "Back", () => { book.close(); history.back(); }), h("div.grow", {}, h("b.cut", {style: "display:block"}, d.book.title), where), round("list", "Sections", e => menu(e.currentTarget, d.chapters.map((_, i) => [`Section ${i + 1}`, () => { c = i; want = 0; open(); }, i === c]))), round("up", "Previous section", () => turn(-1)), round("down", "Next section", () => turn(1))), f);
  book = {close() { store(); clearInterval(timer); removeEventListener("keydown", keys); box.remove(); book = null; show(true); }}; addEventListener("keydown", keys); document.body.append(box); history.pushState({book: true}, ""); open();
}

// ---- frame
function go(where) { location.hash = where; }
let round_ = 0;
const trail = [];   // the pages before this one, so that "back" never leaves the app
function step(to) {
  const last = trail.at(-1);
  if (last?.startsWith("search/") && to.startsWith("search/")) trail[trail.length - 1] = to;
  else if (trail.length > 1 && trail.at(-2) === to) trail.pop();
  else if (last !== to) trail.push(to);
}
function goBack() { if (trail.length > 1) history.back(); else go({show: "shows", playlist: "music"}[(trail[0] || "").split("/")[0]] || "home"); }
async function show(same) {
  if (!me) return; const mine = ++round_, [page, ...arg] = decodeURIComponent(location.hash.slice(1) || "home").split("/"), y = scrollY;
  const make = Object.hasOwn(PAGES, page) && typeof PAGES[page] === "function" && (page !== "dashboard" || me.role === "admin") ? PAGES[page] : PAGES.home;
  if (!["home", "show"].includes(page)) sky("");
  try {
    const got = await make(arg.join("/")); if (mine !== round_ || !me) return;
    const m = h("main", {}, got); if (same === true) m.style.animation = "none"; $("main").replaceWith(m); scrollTo(0, same === true ? y : 0);
    $(".now")?.remove(); $("nav").pick({show: "shows", playlist: "music"}[page] || page); sound.mark(); step([page, ...arg].join("/")); $("header").classList.toggle("back", !["home", "shows", "music", "books", "dashboard"].includes(page));
    const f = $(".find"); if (f && f !== document.activeElement) f.value = page === "search" ? arg.join("/") : "";
  } catch (e) { toast(e.message); }
}
function frame() {
  const tabs = seg([["home", "Home", "home"], ["shows", "Anime", "film"], ["music", "Music", "note"], ["books", "Books", "book"], ...(me.role === "admin" ? [["dashboard", "Dashboard", "gear"]] : [])].map(([k, n, i]) => [k, [icon(i), h("span", {}, n)]]), "home", k => { if (location.hash === "#" + k) scrollTo({top: 0, behavior: "smooth"}); else go(k); }, "nav"); let t = 0;
  const find = h("input.find", {placeholder: "Search", type: "search", "aria-label": "Search", oninput: () => { clearTimeout(t); t = setTimeout(() => { const q = find.value.trim(); if (q) { const to = "#search/" + encodeURIComponent(q); if (location.hash.startsWith("#search")) { history.replaceState(null, "", to); show(true); } else go(to.slice(1)); } else if (location.hash.startsWith("#search")) history.back(); }, 220); }});
  const person = h("button", {title: me.name, "aria-label": "Your account", onclick: e => menu(e.currentTarget, [["Profile", () => go("profile")], IOS && !HOME && ["Get the app", install], ["Sign out", async () => { await api("logout", {}); location.reload(); }]])}, face(me, 36));
  const bar = h("header", {}, round("left", "Back", goBack, ".backward"), h("b.brand", {}, info.name || "Lunoriyfin"), tabs, h("div.grow"), find, person); $("#app").replaceChildren(bar, h("main")); onscroll = () => bar.classList.toggle("low", scrollY > 4); onscroll();
}
function door() {
  const box = h("div.door"), enter = name => {
    const p = info.people.find(x => x.name === name), f = h("form", {onsubmit: attempt(async () => { const d = new FormData(f); await api("login", {name: name || d.get("name"), password: d.get("password"), stay: !!d.get("stay")}); start(); })}, p ? [face(p, 104), h("h2", {}, name), h("input", {name: "user", value: name, autocomplete: "username", hidden: true})] : field("Name", "name", "", "text", {required: true, autocomplete: "username"}),
      field("Password", "password", "", "password", {required: true, autocomplete: "current-password"}), check("Stay signed in", "stay", true), h("button.go", {}, "Sign in"), h("button.chip", {type: "button", onclick: choose}, "Back"));
    box.replaceChildren(f); f.querySelector("input[type=password]").focus();
  }, choose = () => box.replaceChildren(h("h1", {}, "Who is watching?"), h("div.people", {}, info.people.map(p => h("button", {onclick: () => enter(p.name)}, face(p, 104), p.name))), hint());
  choose(); $("#app").replaceChildren(box); $("#over").replaceChildren();
}
async function start() { info = await api("state"); document.title = info.name; me = info.me; if (!me) { sound.a.pause(); $(".island")?.remove(); return door(); } frame(); show(); sound.back().catch(() => {}); }
addEventListener("popstate", () => { $("#over").replaceChildren(); if (film?.close) film.close(true); else if (book) book.close(); });
addEventListener("hashchange", () => { if (!film && !book) show(); });
addEventListener("pagehide", () => { film?.store?.(); if (sound.track) sound.keep(); });
addEventListener("keydown", e => { if (e.key === "Escape") $("#over").lastChild?.remove(); if (e.key === "/" && !/INPUT|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); $(".find")?.focus(); } });
let left = 0;
addEventListener("visibilitychange", () => { if (document.hidden) { left = Date.now(); film?.store?.(); if (sound.track) sound.keep(); } else if (me && Date.now() - left > 120000 && !film && !book && !$("#over").children.length) show(true); });
if (IOS) splash();
start().catch(() => $("#app").replaceChildren(h("div.door", {}, h("h1", {}, "Not reachable"), h("p.dim", {}, "Is the computer on, and are you in the same Wi-Fi?"), h("button.go", {onclick: () => location.reload()}, "Try again"))));
