"""The few parts of libmpv that Lunoriyfin needs, straight through ctypes."""
import ctypes as c
import ctypes.util
import locale
import os
import threading

from gi.repository import GLib

lib = c.CDLL("libmpv.so.2")
EVENT_END, EVENT_LOADED, EVENT_PROPERTY, EVENT_SHUTDOWN = 7, 8, 22, 1
FLAG, INT, DOUBLE, NODE_STRING = 3, 4, 5, 1


class Event(c.Structure):
    _fields_ = [("id", c.c_int), ("error", c.c_int), ("reply", c.c_uint64), ("data", c.c_void_p)]


class Property(c.Structure):
    _fields_ = [("name", c.c_char_p), ("format", c.c_int), ("data", c.c_void_p)]


class EndFile(c.Structure):
    _fields_ = [("reason", c.c_int), ("error", c.c_int)]


class Param(c.Structure):
    _fields_ = [("type", c.c_int), ("data", c.c_void_p)]


GetProc = c.CFUNCTYPE(c.c_void_p, c.c_void_p, c.c_char_p)
Wake = c.CFUNCTYPE(None, c.c_void_p)


class GLInit(c.Structure):
    _fields_ = [("get", GetProc), ("ctx", c.c_void_p)]


class Fbo(c.Structure):
    _fields_ = [("fbo", c.c_int), ("w", c.c_int), ("h", c.c_int), ("format", c.c_int)]


for name, result, args in (("mpv_create", c.c_void_p, []), ("mpv_initialize", c.c_int, [c.c_void_p]), ("mpv_set_option_string", c.c_int, [c.c_void_p, c.c_char_p, c.c_char_p]),
                           ("mpv_set_property_string", c.c_int, [c.c_void_p, c.c_char_p, c.c_char_p]), ("mpv_get_property_string", c.c_void_p, [c.c_void_p, c.c_char_p]),
                           ("mpv_free", None, [c.c_void_p]), ("mpv_command_async", c.c_int, [c.c_void_p, c.c_uint64, c.POINTER(c.c_char_p)]),
                           ("mpv_observe_property", c.c_int, [c.c_void_p, c.c_uint64, c.c_char_p, c.c_int]), ("mpv_wait_event", c.POINTER(Event), [c.c_void_p, c.c_double]),
                           ("mpv_set_wakeup_callback", None, [c.c_void_p, Wake, c.c_void_p]), ("mpv_terminate_destroy", None, [c.c_void_p]),
                           ("mpv_render_context_create", c.c_int, [c.POINTER(c.c_void_p), c.c_void_p, c.POINTER(Param)]),
                           ("mpv_render_context_set_update_callback", None, [c.c_void_p, Wake, c.c_void_p]), ("mpv_render_context_update", c.c_uint64, [c.c_void_p]),
                           ("mpv_render_context_render", c.c_int, [c.c_void_p, c.POINTER(Param)]), ("mpv_render_context_report_swap", None, [c.c_void_p]),
                           ("mpv_render_context_free", None, [c.c_void_p])):
    f = getattr(lib, name)
    f.restype, f.argtypes = result, args
egl = c.CDLL("libEGL.so.1")
egl.eglGetProcAddress.restype, egl.eglGetProcAddress.argtypes = c.c_void_p, [c.c_char_p]


class Mpv:
    """changed(name, value) and ended(reason) arrive in the main loop."""

    def __init__(self, options, watch, changed, ended, loaded=lambda: None):
        locale.setlocale(locale.LC_NUMERIC, "C")
        self.h, self.view, self.changed, self.ended, self.loaded, self.waiting = lib.mpv_create(), None, changed, ended, loaded, False
        base = {"config": "no", "terminal": "no", "osc": "no", "input-default-bindings": "no", "input-vo-keyboard": "no", "ytdl": "no", "load-scripts": "no",
                "audio-client-name": "Lunoriyfin", "idle": "yes", "ao": os.environ.get("LUNORIYFIN_AO", "pipewire,pulse")}
        for k, v in (base | options).items():
            lib.mpv_set_option_string(self.h, k.encode(), str(v).encode())
        if lib.mpv_initialize(self.h) < 0:
            raise RuntimeError("mpv did not start")
        for name, kind in watch.items():
            lib.mpv_observe_property(self.h, 0, name.encode(), {bool: FLAG, int: INT, float: DOUBLE, str: NODE_STRING}[kind])
        self.wake = Wake(self.ring)
        lib.mpv_set_wakeup_callback(self.h, self.wake, None)

    def ring(self, _d):
        if not self.waiting:
            self.waiting = True
            GLib.idle_add(self.read, priority=GLib.PRIORITY_DEFAULT)

    def read(self):
        self.waiting = False
        while self.h:
            e = lib.mpv_wait_event(self.h, 0).contents
            if not e.id:
                break
            if e.id == EVENT_PROPERTY:
                p = c.cast(e.data, c.POINTER(Property)).contents
                kind = {FLAG: c.c_int, INT: c.c_int64, DOUBLE: c.c_double, NODE_STRING: c.c_char_p}.get(p.format)
                value = c.cast(p.data, c.POINTER(kind)).contents.value if kind and p.data else None
                self.changed(p.name.decode(), value.decode(errors="replace") if isinstance(value, bytes) else bool(value) if p.format == FLAG else value)
            elif e.id == EVENT_LOADED:
                self.loaded()
            elif e.id == EVENT_END:
                self.ended(c.cast(e.data, c.POINTER(EndFile)).contents.reason)   # 0 end, 2 stop, 4 error
        return False

    def do(self, *args):
        if self.h:
            words = (c.c_char_p * (len(args) + 1))(*[str(a).encode() for a in args], None)
            lib.mpv_command_async(self.h, 0, words)

    def __setitem__(self, name, value):
        if self.h:
            lib.mpv_set_property_string(self.h, name.encode(), (("yes" if value else "no") if isinstance(value, bool) else str(value)).encode())

    def __getitem__(self, name):
        p = lib.mpv_get_property_string(self.h, name.encode()) if self.h else None
        if not p:
            return None
        text = c.string_at(p).decode(errors="replace")
        lib.mpv_free(p)
        return text

    # ---- drawing into a GL framebuffer; the context has to be current
    def open_view(self, ready):
        self.find = GetProc(lambda _c, name: egl.eglGetProcAddress(name))
        init, api = GLInit(self.find, None), c.create_string_buffer(b"opengl")
        params = (Param * 3)(Param(1, c.cast(api, c.c_void_p)), Param(2, c.cast(c.pointer(init), c.c_void_p)), Param(0, None))
        view = c.c_void_p()
        if lib.mpv_render_context_create(c.byref(view), self.h, params) < 0:
            raise RuntimeError("mpv cannot draw here")
        self.view, self.tell = view, Wake(lambda _d: ready())
        lib.mpv_render_context_set_update_callback(view, self.tell, None)

    def draw(self, fbo, w, h):
        target, flip, block = Fbo(fbo, w, h, 0), c.c_int(1), c.c_int(0)
        params = (Param * 4)(Param(3, c.cast(c.pointer(target), c.c_void_p)), Param(4, c.cast(c.pointer(flip), c.c_void_p)), Param(12, c.cast(c.pointer(block), c.c_void_p)), Param(0, None))
        lib.mpv_render_context_render(self.view, params)

    def fresh(self):
        return bool(self.view) and bool(lib.mpv_render_context_update(self.view) & 1)

    def close_view(self):
        if self.view:
            lib.mpv_render_context_set_update_callback(self.view, Wake(), None)
            lib.mpv_render_context_free(self.view)
            self.view = None

    def close(self):
        if self.h:
            lib.mpv_set_wakeup_callback(self.h, Wake(), None)
            h, self.h = self.h, None
            threading.Thread(target=lib.mpv_terminate_destroy, args=(h,)).start()   # takes a moment, nobody has to wait for it
