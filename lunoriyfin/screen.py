"""The picture of the player. Glass panels over the video use the same formula as the desktop."""
import ctypes as c

from gi.repository import Gdk, GLib, Gtk

gl = c.CDLL("libGLESv2.so.2")
gl.glUniform1f.argtypes = [c.c_int, c.c_float]
gl.glUniform2f.argtypes = [c.c_int, c.c_float, c.c_float]
gl.glUniform4f.argtypes = [c.c_int] + [c.c_float] * 4
gl.glClearColor.argtypes = [c.c_float] * 4
TEX, FB, READ, DRAW, LINEAR, COLOR, RGBA8 = 0x0DE1, 0x8D40, 0x8CA8, 0x8CA9, 0x2601, 0x4000, 0x8058
VERTEX = """#version 300 es
precision highp float;
uniform vec4 box; uniform vec2 full; out vec2 p; uniform vec4 inner;
void main() { vec2 k = vec2(gl_VertexID & 1, gl_VertexID >> 1); vec2 s = box.xy + k * box.zw; p = s - inner.xy; gl_Position = vec4(s.x / full.x * 2. - 1., 1. - s.y / full.y * 2., 0., 1.); }"""
FRAGMENT = """#version 300 es
precision highp float;
in vec2 p; out vec4 o; uniform sampler2D src; uniform vec4 inner; uniform vec2 full; uniform float radius, k, alpha;
float sdf(vec2 q) { vec2 h = inner.zw * .5; float r = min(radius, min(h.x, h.y)); vec2 a = abs(q - h) - h + vec2(r); return length(max(a, 0.)) + min(max(a.x, a.y), 0.) - r; }
vec3 tap(vec2 q) { vec2 s = (inner.xy + q) / full; return textureLod(src, clamp(vec2(s.x, 1. - s.y), .002, .998), 2.7).rgb; }
void main() {
  float d = sdf(p); vec2 n = vec2(sdf(p + vec2(1, 0)) - sdf(p - vec2(1, 0)), sdf(p + vec2(0, 1)) - sdf(p - vec2(0, 1))); n /= max(length(n), .001);
  if (d > .5) { float s = sdf(p - vec2(0., 7. * k)); o = vec4(0., 0., 0., .30 * exp(-max(s, 0.) / (13. * k)) * alpha); return; }
  float e = clamp(1. + d / (22. * k), 0., 1.), lens = e * e * e; vec2 at = p - n * lens * 26. * k; float blur = 24. * k * (1. - .55 * lens), sum = 0.; vec3 col = vec3(0.);
  for (int i = 0; i < 24; i++) { float f = (float(i) + .5) / 24., a = float(i) * 2.39996323, w = exp(-2. * f); col += tap(at + vec2(cos(a), sin(a)) * sqrt(f) * blur) * w; sum += w; }
  col /= sum; col.r = mix(col.r, tap(at - n * lens * 7. * k).r, lens * .35); col.b = mix(col.b, tap(at + n * lens * 7. * k).b, lens * .35);
  float l = dot(col, vec3(.2126, .7152, .0722)); col = mix(vec3(l), col, 1.3); col *= mix(1., .5, smoothstep(.25, .9, l)); col = mix(col, vec3(.055, .07, .11), .36);
  float light = .35 + .65 * abs(dot(n, normalize(vec2(-.55, -.83)))); col += .8 * light * (.42 * smoothstep(-2.2 * k, -.9 * k, d) + .10 * lens);
  float m = clamp(.5 - d, 0., 1.) * alpha; o = vec4(clamp(col, 0., 1.) * m, m);
}"""


class Screen(Gtk.GLArea):
    def __init__(self, mpv, panels, begin):
        super().__init__(hexpand=True, vexpand=True, auto_render=False)
        self.mpv, self.panels, self.begin, self.full, self.small, self.size, self.frames, self.asked = mpv, panels, begin, None, None, None, 0, False
        self.set_allowed_apis(Gdk.GLAPI.GLES)   # GTK shares its pictures through OpenGL ES
        self.set_required_version(3, 0)
        self.connect("realize", self.start)
        self.connect("unrealize", self.end)
        self.connect("render", self.paint)

    def start(self, _a):
        self.make_current()
        if self.get_error():
            raise RuntimeError(self.get_error().message)
        self.mpv.open_view(self.ready)
        self.program = gl.glCreateProgram()
        for kind, text in ((0x8B31, VERTEX), (0x8B30, FRAGMENT)):
            s, src, ok = gl.glCreateShader(kind), c.c_char_p(text.encode()), c.c_int()
            gl.glShaderSource(s, 1, c.byref(src), None)
            gl.glCompileShader(s)
            gl.glGetShaderiv(s, 0x8B81, c.byref(ok))
            if not ok.value:
                log = c.create_string_buffer(2000)
                gl.glGetShaderInfoLog(s, 2000, None, log)
                raise RuntimeError(log.value.decode())
            gl.glAttachShader(self.program, s)
        gl.glLinkProgram(self.program)
        self.at = {n: gl.glGetUniformLocation(self.program, n.encode()) for n in ("box", "full", "inner", "radius", "k", "alpha", "src")}
        vao = c.c_uint()
        gl.glGenVertexArrays(1, c.byref(vao))
        self.vao = vao.value
        self.begin()   # mpv drops the picture when a file opens before there is a place to draw

    def end(self, _a):
        self.make_current()
        if self.get_error():
            return
        self.mpv.close_view()
        self.drop()
        gl.glDeleteProgram(self.program)

    def drop(self):
        for fbo, tex in filter(None, (self.full, self.small)):
            gl.glDeleteFramebuffers(1, c.byref(c.c_uint(fbo)))
            gl.glDeleteTextures(1, c.byref(c.c_uint(tex)))
        self.full = self.small = self.size = None

    def ready(self):   # called from mpv's thread
        if not self.asked:
            self.asked = True
            GLib.idle_add(self.look, priority=GLib.PRIORITY_HIGH_IDLE)

    def look(self):
        self.asked = False
        if self.mpv.fresh():
            self.queue_render()
        return False

    def buffer(self, w, h):
        tex, fbo = c.c_uint(), c.c_uint()
        gl.glGenTextures(1, c.byref(tex))
        gl.glBindTexture(TEX, tex)
        gl.glTexImage2D(TEX, 0, RGBA8, w, h, 0, 0x1908, 0x1401, None)
        for name, value in ((0x2801, LINEAR), (0x2800, LINEAR), (0x2802, 0x812F), (0x2803, 0x812F)):
            gl.glTexParameteri(TEX, name, value)
        gl.glGenFramebuffers(1, c.byref(fbo))
        gl.glBindFramebuffer(FB, fbo)
        gl.glFramebufferTexture2D(FB, 0x8CE0, TEX, tex, 0)
        return fbo.value, tex.value

    def paint(self, _a, _ctx):
        k = self.get_native().get_surface().get_scale()
        w, h, target = max(1, round(self.get_width() * k)), max(1, round(self.get_height() * k)), c.c_int()
        gl.glGetIntegerv(0x8CA6, c.byref(target))
        panels = [p for p in self.panels() if p[2] > .004]
        if not panels:   # nothing on top: mpv draws straight into the window
            if self.full:
                self.drop()
            gl.glBindFramebuffer(FB, target)
            self.mpv.draw(target.value, w, h)
            self.frames += 1
            return True
        if self.size != (w, h):
            self.drop()
            self.size, self.full, self.small = (w, h), self.buffer(w, h), self.buffer(max(1, w // 2), max(1, h // 2))
        self.mpv.draw(self.full[0], w, h)
        gl.glDisable(0x0C11)
        gl.glBindFramebuffer(READ, self.full[0])
        for fbo, x, y in ((self.small[0], w // 2, h // 2), (target.value, w, h)):
            gl.glBindFramebuffer(DRAW, fbo)
            gl.glBlitFramebuffer(0, 0, w, h, 0, 0, x, y, COLOR, LINEAR if x != w else 0x2600)
        gl.glBindFramebuffer(FB, target)
        gl.glViewport(0, 0, w, h)
        gl.glUseProgram(self.program)
        gl.glBindVertexArray(self.vao)
        gl.glActiveTexture(0x84C0)
        gl.glBindTexture(TEX, self.small[1])
        gl.glTexParameteri(TEX, 0x2801, 0x2703)   # soft small copies: a smooth blur with few samples
        gl.glGenerateMipmap(TEX)
        gl.glUniform1i(self.at["src"], 0)
        gl.glUniform2f(self.at["full"], w, h)
        gl.glUniform1f(self.at["k"], k)
        gl.glEnable(0x0BE2)
        gl.glBlendFunc(1, 0x0303)
        for rect, radius, alpha in panels:
            x, y, pw, ph = (v * k for v in rect)
            far = 44 * k
            gl.glUniform4f(self.at["inner"], x, y, pw, ph)
            gl.glUniform4f(self.at["box"], x - far, y - far, pw + 2 * far, ph + 2 * far)
            gl.glUniform1f(self.at["radius"], radius * k)
            gl.glUniform1f(self.at["alpha"], alpha)
            gl.glDrawArrays(5, 0, 4)
        gl.glDisable(0x0BE2)
        gl.glUseProgram(0)
        self.frames += 1
        return True
