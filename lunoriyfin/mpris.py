"""Tells the desktop what is playing, so that the island, media keys and the lock screen work."""
from gi.repository import Gio, GLib

from .library import ART

XML = """<node><interface name='org.mpris.MediaPlayer2'><method name='Raise'/><method name='Quit'/><property name='CanQuit' type='b' access='read'/><property name='CanRaise' type='b' access='read'/>
<property name='HasTrackList' type='b' access='read'/><property name='Identity' type='s' access='read'/><property name='DesktopEntry' type='s' access='read'/>
<property name='SupportedUriSchemes' type='as' access='read'/><property name='SupportedMimeTypes' type='as' access='read'/></interface>
<interface name='org.mpris.MediaPlayer2.Player'><method name='Next'/><method name='Previous'/><method name='Pause'/><method name='PlayPause'/><method name='Stop'/><method name='Play'/>
<method name='Seek'><arg direction='in' type='x'/></method><method name='SetPosition'><arg direction='in' type='o'/><arg direction='in' type='x'/></method><signal name='Seeked'><arg type='x'/></signal>
<property name='PlaybackStatus' type='s' access='read'/><property name='Rate' type='d' access='read'/><property name='Metadata' type='a{sv}' access='read'/><property name='Volume' type='d' access='readwrite'/>
<property name='Position' type='x' access='read'/><property name='MinimumRate' type='d' access='read'/><property name='MaximumRate' type='d' access='read'/><property name='CanGoNext' type='b' access='read'/>
<property name='CanGoPrevious' type='b' access='read'/><property name='CanPlay' type='b' access='read'/><property name='CanPause' type='b' access='read'/><property name='CanSeek' type='b' access='read'/>
<property name='CanControl' type='b' access='read'/></interface></node>"""
PATH, PLAYER = "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player"


class Mpris:
    """source: whoever plays right now, with title, artist, album, cover, length, position(), playing, toggle(), next(), previous(), seek()"""

    def __init__(self, app):
        self.app, self.source, self.bus, self.name = app, None, None, 0

    def on(self, source):
        self.source = source
        if source and not self.name:
            self.name = Gio.bus_own_name(Gio.BusType.SESSION, "org.mpris.MediaPlayer2.lunoriyfin", Gio.BusNameOwnerFlags.NONE, self.start, None, None)
        elif not source and self.name:
            Gio.bus_unown_name(self.name)
            self.name = 0
        self.tell()

    def start(self, bus, _n):
        if not self.bus:
            self.bus = bus
            for i in Gio.DBusNodeInfo.new_for_xml(XML).interfaces:
                bus.register_object_with_closures2(PATH, i, self.call, self.read, self.write)

    def facts(self):
        s, v = self.source, GLib.Variant
        if not s:
            return {"PlaybackStatus": v("s", "Stopped"), "Metadata": v("a{sv}", {})}
        about = {"mpris:trackid": v("o", f"/io/github/lunoriy/item{abs(hash(s.key)) % 10**9}"), "xesam:title": v("s", s.title), "xesam:artist": v("as", [s.artist] if s.artist else []),
                 "xesam:album": v("s", s.album or ""), "mpris:length": v("x", int((s.length or 0) * 1e6))}
        if s.cover:
            about["mpris:artUrl"] = v("s", (ART / s.cover).as_uri())
        return {"PlaybackStatus": v("s", "Playing" if s.playing else "Paused"), "Metadata": v("a{sv}", about)}

    def tell(self):
        if self.bus:
            self.bus.emit_signal(None, PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged", GLib.Variant("(sa{sv}as)", (PLAYER, self.facts(), [])))

    def jumped(self):
        if self.bus and self.source:
            self.bus.emit_signal(None, PATH, PLAYER, "Seeked", GLib.Variant("(x)", (int(self.source.position() * 1e6),)))

    def read(self, _b, _s, _p, _i, name):
        v, s = GLib.Variant, self.source
        fixed = {"Identity": v("s", "Lunoriyfin"), "DesktopEntry": v("s", self.app.get_application_id()), "CanQuit": v("b", True), "CanRaise": v("b", True), "HasTrackList": v("b", False),
                 "SupportedUriSchemes": v("as", []), "SupportedMimeTypes": v("as", []), "Rate": v("d", 1), "MinimumRate": v("d", 1), "MaximumRate": v("d", 1),
                 "Volume": v("d", self.app.lib.settings["volume"] / 100), "Position": v("x", int((s.position() if s else 0) * 1e6))}
        return fixed.get(name) or self.facts().get(name) or v("b", True)

    def write(self, _b, _s, _p, _i, name, value):
        if name == "Volume":
            self.app.set_volume(value.unpack() * 100)
        return True

    def call(self, _b, _s, _p, _i, name, args, answer):
        s = self.source
        if name == "Raise":
            self.app.activate()
        elif name == "Quit":
            self.app.quit()
        elif s:
            if name == "PlayPause" or name == "Play" and not s.playing or name in ("Pause", "Stop") and s.playing:
                s.toggle()
            elif name in ("Next", "Previous"):
                getattr(s, name.lower())()
            elif name == "Seek":
                s.seek(s.position() + args.unpack()[0] / 1e6)
            elif name == "SetPosition":
                s.seek(args.unpack()[1] / 1e6)
        answer.return_value(None)
