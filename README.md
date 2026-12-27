# Lunoriyfin

A light, native media app for Linux: series, music and books in one place, with accounts and an optional server for the browsers and phones in your home. GTK 4, Python and libmpv.

![Home](images/home.jpg)

| Series | Episodes |
| --- | --- |
| ![Series](images/series.jpg) | ![Episodes](images/show.jpg) |

| Music | Dashboard |
| --- | --- |
| ![Music](images/music.jpg) | ![Dashboard](images/dashboard.jpg) |

The pictures show an invented demo library.

## What it does
- Series with covers, texts and genres (AniList and TVmaze), resume, next episode, finding of openings and endings.
- Music with playlists, shuffle and media keys, and a reader for EPUB books.
- Accounts with password, picture and roles. Administrators decide who may see which library.
- Server for the home network: web app in the browser, on the iPhone as an icon on the Home Screen, no App Store needed.
- It only reads your media folders and never writes there.

## Install
```sh
sudo pacman -S python-gobject python-numpy libadwaita webkitgtk-6.0 mpv ffmpeg   # Arch Linux
git clone https://github.com/Lunoriy/lunoriyfin.git
cd lunoriyfin
./install.sh            # ./install.sh --remove takes it away again
```
Start **Lunoriyfin** from the app menu and create the administrator account. Then add your folders in the Dashboard under Libraries. The defaults are `/srv/media/Anime`, `/srv/media/Musik` and `/srv/media/epub`, if they exist.

Series folders look like `Name (2024)/Season 001/S001E001 - Title.mkv`. An id in the name makes the match exact: `Name (2024) [imdbid-tt1234567] [anilistid-12345]`.

## Network
Turn it on in the Dashboard. It runs as the user service `lunoriyfin` on port 8097, with plain http: **use it in your home network only, never open the port to the internet.** Optional: `qrencode` for the code to scan, `avahi` for the name `<host>.local`.

Data is in `~/.local/share/lunoriyfin`, the film cache in `~/.cache/lunoriyfin` (at most 6 GB). When online covers are on, only the names of series and songs are sent. The glass blur behind the window needs a desktop that provides it, such as [liquid-glass](https://github.com/Lunoriy/liquid-glass).

## For developers
- `library.py` scan + database. Tables hold the common facts, the temp views `show`, `ep`, `track`, `book`, `day` add the state of the current person (`act()`) and leave out libraries they may not see. Always ask the views, never the tables, for anything people see.
- `accounts.py` people, passwords (scrypt), sessions, pictures, libraries; `server.py` + `web/` network; `people.py` login, profile, dashboard, playlists in the app.
- `meta.py` AniList/TVmaze, `intro.py` opening/ending finder, `mpv.py` + `screen.py` video and glass, `player.py`, `music.py`, `reader.py`, `app.py` pages, `parts.py` building blocks, `motion.py` animations.
- Do not name a CSS class `top`: GTK uses it inside sliders.
- Tests: `cd tests && python3 test_core.py && python3 test_server.py`

License: MIT
