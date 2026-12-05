#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
qr-share — شارك أي ملف عبر الشبكة المحلية برمز QR.

الاستخدام:
    qr-share FILE [FILE ...]        # يفتح نافذة QR وخادماً محلياً
    qr-share --no-gui FILE ...      # بلا واجهة (يطبع الرابط ويعمل في الطرفية)
    qr-share --ttl 3600 FILE ...     # مدة المشاركة بالثواني (افتراضي 7200)

ملاحظة: يُستدعى تلقائياً من قائمة الزر الأيمن في Nautilus عبر
~/.local/share/nautilus/scripts/
"""

__version__ = "0.1.0"

import argparse
import html
import mimetypes
import os
import socket
import struct
import sys
import threading
import time
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# دعم التشغيل كملف مثبت (~/.local/bin) أو كحزمة Python (python -m qrshare)
_HERE = os.path.dirname(os.path.realpath(__file__))
for _cand in (
    _HERE,  # packaged alongside qrcodegen.py
    os.path.abspath(os.path.join(_HERE, "..", "lib", "qrshare")),  # ~/.local layout
    os.path.expanduser("~/.local/lib/qrshare"),
):
    if os.path.isfile(os.path.join(_cand, "qrcodegen.py")) and _cand not in sys.path:
        sys.path.insert(0, _cand)

APP_NAME = "مشاركة عبر QR"
DEFAULT_TTL = 2 * 60 * 60  # ساعتان


# --------------------------------------------------------------------------
# أدوات مساعدة
# --------------------------------------------------------------------------

def human_size(n: int) -> str:
    for unit in ("بايت", "ك.ب", "م.ب", "ج.ب", "ت.ب"):
        if n < 1024 or unit == "ت.ب":
            if unit == "بايت":
                return f"{n} بايت"
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n} بايت"


def lan_ip() -> str:
    """أفضل تخمين لعنوان الجهاز في الشبكة المحلية."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("1.1.1.1", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        finally:
            s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def quote(name: str) -> str:
    return urllib.parse.quote(name, safe="")


# --------------------------------------------------------------------------
# توليد QR (بدون أي اعتماديات خارجية سوى qrcodegen.py المرفق)
# --------------------------------------------------------------------------

def qr_png(text: str, path: str, target_px: int = 420) -> str:
    import qrcodegen  # noqa: E402  (مكتبة Nayuki، ملف واحد، رخصة MIT)

    qr = qrcodegen.QrCode.encode_text(text, qrcodegen.QrCode.Ecc.MEDIUM)
    size = qr.get_size()
    border = 4
    total = size + border * 2
    scale = max(1, round(target_px / total))
    px = total * scale

    # صورة رمادية 8-بت: 0 أسود، 255 أبيض
    rows = []
    for y in range(px):
        row = bytearray(px)
        gy = y // scale - border
        for x in range(px):
            gx = x // scale - border
            dark = 0 <= gx < size and 0 <= gy < size and qr.get_module(gx, gy)
            row[x] = 0 if dark else 255
        rows.append(bytes(row))

    raw = b"".join(b"\x00" + r for r in rows)
    compressed = zlib.compress(raw, 9)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", px, px, 8, 0, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", compressed)
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    return path


# --------------------------------------------------------------------------
# خادم HTTP لتحميل الملفات
# --------------------------------------------------------------------------

class ShareServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, files: dict, base_url_getter):
        self.files = files                 # name -> absolute path
        self.base_url_getter = base_url_getter
        self.last_activity = time.time()
        super().__init__(("0.0.0.0", 0), Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "QrShare/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------------------------
    def do_GET(self):
        self._handle(send_body=True)

    def do_HEAD(self):
        self._handle(send_body=False)

    # ------------------------------------------------------------------
    def _handle(self, send_body: bool):
        self.server.last_activity = time.time()
        try:
            split = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(split.path, encoding="utf-8",
                                        errors="surrogatepass")
        except Exception:
            return self._simple(400, "طلب غير صالح")

        if path == "/__health":
            return self._simple(200, "ok")

        files = self.server.files
        if path in ("", "/"):
            if len(files) == 1:
                name = next(iter(files))
                self.send_response(302)
                self.send_header("Location", "/" + quote(name))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._index(send_body)

        name = path.lstrip("/")
        if name not in files:
            return self._simple(404, "الملف غير موجود أو انتهت المشاركة")

        return self._send_file(files[name], name, send_body)

    # ------------------------------------------------------------------
    def _send_file(self, fs_path: str, name: str, send_body: bool):
        try:
            fh = open(fs_path, "rb")
        except OSError:
            return self._simple(403, "تعذّر قراءة الملف")

        with fh:
            st = os.fstat(fh.fileno())
            total = st.st_size
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"

            start, end = 0, total - 1
            status = 200
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                spec = rng[6:].split(",")[0].strip()
                try:
                    a, _, b = spec.partition("-")
                    if a:
                        start = int(a)
                        end = int(b) if b else total - 1
                    elif b:
                        start = max(0, total - int(b))
                        end = total - 1
                    start = max(0, start)
                    end = min(end, total - 1)
                    if start > end or start >= total:
                        raise ValueError
                    status = 206
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

            length = end - start + 1
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range",
                                 f"bytes {start}-{end}/{total}")
            self.send_header("Content-Disposition",
                             "attachment; filename*=UTF-8''" + quote(name))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

            if not send_body:
                return
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                remaining -= len(chunk)

    # ------------------------------------------------------------------
    def _index(self, send_body: bool = True):
        files = self.server.files
        base = self.server.base_url_getter()
        rows = []
        for name, fs_path in files.items():
            try:
                size = os.path.getsize(fs_path)
            except OSError:
                size = 0
            rows.append(
                '<li><a href="/{q}">{n}</a>'
                '<span class="sz">{s}</span></li>'.format(
                    q=quote(name), n=html.escape(name), s=human_size(size)))
        body = """<!doctype html><html lang="ar" dir="rtl"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ملفات مشتركة</title><style>
:root{color-scheme:light dark}
body{font-family:system-ui,"Noto Naskh Arabic",sans-serif;margin:0;
background:#0f1115;color:#e8eaed;display:flex;justify-content:center}
main{width:min(680px,92vw);padding:32px 0 64px}
h1{font-size:1.35rem;margin:0 0 4px}
p.sub{margin:0 0 24px;color:#9aa0a6;font-size:.9rem}
ul{list-style:none;padding:0;margin:0;display:grid;gap:10px}
li{display:flex;align-items:center;gap:12px;background:#1a1d23;
border:1px solid #262a31;border-radius:14px;padding:14px 16px}
li a{color:#c8e6ff;text-decoration:none;font-weight:600;overflow-wrap:anywhere;flex:1}
li a:hover{text-decoration:underline}
.sz{color:#9aa0a6;font-size:.8rem;white-space:nowrap}
footer{margin-top:28px;color:#6b7076;font-size:.8rem}
@media(prefers-color-scheme:light){body{background:#f6f7f9;color:#1b1c1e}
li{background:#fff;border-color:#e3e5e8}li a{color:#0b57d0}.sz,p.sub{color:#5f6368}}
</style></head><body><main>
<h1>ملفات مشتركة</h1>
<p class="sub">اضغط على الملف لتحميله مباشرة. المشاركة عبر الشبكة المحلية.</p>
<ul>__ROWS__</ul>
<footer>__BASE__</footer>
</main></body></html>"""
        body = body.replace("__ROWS__", "\n".join(rows)).replace(
            "__BASE__", html.escape(base))

        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not send_body:
            return
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    # ------------------------------------------------------------------
    def _simple(self, code: int, msg: str):
        data = ("<!doctype html><meta charset='utf-8'>"
                "<body style='font-family:system-ui;text-align:center;"
                "padding:40px'>{}</body>").format(html.escape(msg)).encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass


# --------------------------------------------------------------------------
# الواجهة الرسومية (GTK4)
# --------------------------------------------------------------------------

def human_duration(seconds: int) -> str:
    minutes = max(1, seconds // 60)
    if minutes >= 120 and minutes % 60 == 0:
        return "%d ساعة" % (minutes // 60)
    if minutes >= 60:
        h, m = divmod(minutes, 60)
        return "%d ساعة و%d دقيقة" % (h, m) if m else "%d ساعة" % h
    return "%d دقيقة" % minutes


def gui(server, url: str, names, ttl: int, png_path: str):
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk, Gdk, GLib

    app = Gtk.Application(application_id="io.github.qrshare.p%d" % os.getpid())

    state = {"done": False}

    def stop_and_quit(*_a):
        if state["done"]:
            return
        state["done"] = True
        try:
            threading.Thread(target=server.shutdown, daemon=True).start()
        except Exception:
            pass
        app.quit()
        return False

    def on_activate(a):
        win = Gtk.ApplicationWindow(application=a, title=APP_NAME)
        win.set_default_size(440, 640)
        win.connect("close-request", stop_and_quit)

        header = Gtk.HeaderBar()
        header.set_title_widget(Gtk.Label(label=APP_NAME))
        win.set_titlebar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)
        win.set_child(box)

        pixbuf = Gdk.Texture.new_from_filename(png_path)
        picture = Gtk.Picture.new_for_paintable(pixbuf)
        picture.set_can_shrink(True)
        picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        picture.set_size_request(320, 320)
        picture.set_halign(Gtk.Align.CENTER)
        pic_frame = Gtk.Frame()
        pic_frame.set_child(picture)
        pic_frame.add_css_class("card")
        box.append(pic_frame)

        hint = Gtk.Label(label="امسح الرمز بالكاميرا للتحميل مباشرة")
        hint.add_css_class("dim-label")
        box.append(hint)

        if len(names) == 1:
            title = Gtk.Label(label=names[0])
            title.set_wrap(True)
            title.set_justify(Gtk.Justification.CENTER)
            title.add_css_class("title-4")
            box.append(title)
        else:
            title = Gtk.Label(label="%d ملفات مشتركة" % len(names))
            title.add_css_class("title-4")
            box.append(title)
            lst = Gtk.Label(label="\n".join("• " + n for n in names[:6])
                            + ("\n…" if len(names) > 6 else ""))
            lst.set_wrap(True)
            lst.set_justify(Gtk.Justification.CENTER)
            lst.add_css_class("dim-label")
            box.append(lst)

        link = Gtk.Entry()
        link.set_text(url)
        link.set_editable(False)
        link.set_hexpand(True)
        box.append(link)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10,
                       homogeneous=True)
        copy_btn = Gtk.Button(label="نسخ الرابط")
        copy_btn.add_css_class("suggested-action")
        stop_btn = Gtk.Button(label="إيقاف المشاركة")
        stop_btn.add_css_class("destructive-action")
        btns.append(copy_btn)
        btns.append(stop_btn)
        box.append(btns)

        footer = Gtk.Label(
            label="يعمل على الشبكة المحلية فقط • تتوقف تلقائياً بعد %s"
                  % human_duration(ttl))
        footer.add_css_class("dim-label")
        footer.set_wrap(True)
        box.append(footer)

        toast = Gtk.Label(label="")
        box.append(toast)

        def on_copy(_b):
            clip = Gdk.Display.get_default().get_clipboard()
            clip.set(url)
            toast.set_text("✓ تم نسخ الرابط")

        copy_btn.connect("clicked", on_copy)
        stop_btn.connect("clicked", stop_and_quit)

        win.present()

    app.connect("activate", on_activate)
    GLib.timeout_add_seconds(max(30, ttl), stop_and_quit)
    app.run([])
    try:
        server.server_close()
    except Exception:
        pass


# --------------------------------------------------------------------------
# الوضع النصي
# --------------------------------------------------------------------------

def run_cli(server, url: str, names, ttl: int = DEFAULT_TTL):
    def out(s=""):
        print(s, flush=True)

    out()
    out("  " + APP_NAME)
    out("  " + "─" * 44)
    for n in names:
        out("  • " + n)
    out("  الرابط: " + url)
    out("  امسح الرمز من نافذة QR، أو الصق الرابط في المتصفح.")
    out("  أوقف المشاركة بـ Ctrl+C.")
    out()
    stop_at = time.time() + max(60, ttl)
    try:
        while True:
            time.sleep(1)
            if time.time() > stop_at:
                break
    except KeyboardInterrupt:
        pass
    finally:
        print("\n  تم إيقاف المشاركة.", flush=True)


# --------------------------------------------------------------------------
# البرنامج الرئيسي
# --------------------------------------------------------------------------

def desktop_notify(title: str, body: str):
    try:
        import subprocess
        subprocess.run(["notify-send", "-a", APP_NAME, "-i",
                        "network-server", title, body],
                       timeout=5, check=False)
    except Exception:
        pass


def show_error(msg: str):
    try:
        import subprocess
        subprocess.run(["zenity", "--error", "--title", APP_NAME,
                        "--text", msg], timeout=60, check=False)
    except Exception:
        print(msg, file=sys.stderr)


def build_manifest(paths):
    files = {}
    skipped = []
    seen = set()
    for raw in paths:
        p = os.path.abspath(os.path.expanduser(raw))
        if not os.path.exists(p):
            skipped.append(os.path.basename(raw) + " (غير موجود)")
            continue
        if os.path.isdir(p):
            skipped.append(os.path.basename(p) + " (مجلد غير مدعوم)")
            continue
        real = os.path.realpath(p)
        if real in seen:
            continue
        seen.add(real)
        name = os.path.basename(p)
        base, ext = os.path.splitext(name)
        i = 2
        while name in files:
            name = f"{base} ({i}){ext}"
            i += 1
        files[name] = p
    return files, skipped


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True, description=APP_NAME)
    ap.add_argument("files", nargs="*", help="الملفات المراد مشاركتها")
    ap.add_argument("--no-gui", action="store_true", help="بلا واجهة رسومية")
    ap.add_argument("--ttl", type=int, default=DEFAULT_TTL,
                    help="مدة المشاركة بالثواني (افتراضي 7200)")
    args = ap.parse_args(argv)

    paths = args.files
    if not paths:
        env = os.environ.get("NAUTILUS_SCRIPT_SELECTED_FILE_PATHS", "")
        paths = [x for x in env.splitlines() if x.strip()]
    if not paths:
        show_error("لم يتم اختيار أي ملف.")
        return 2

    files, skipped = build_manifest(paths)
    if not files:
        show_error("اختر ملفاً واحداً على الأقل (المجلدات غير مدعومة).")
        return 2

    ip = lan_ip()
    holder = {"base": ""}

    def base_url():
        return holder["base"]

    try:
        server = ShareServer(files, base_url)
    except OSError as exc:
        show_error("تعذّر تشغيل الخادم:\n%s" % exc)
        return 1

    port = server.server_address[1]
    single = len(files) == 1
    if single:
        url = "http://%s:%d/%s" % (ip, port, quote(next(iter(files))))
    else:
        url = "http://%s:%d/" % (ip, port)
    holder["base"] = "http://%s:%d/" % (ip, port)

    threading.Thread(target=server.serve_forever, daemon=True).start()

    if skipped:
        desktop_notify(APP_NAME, "تم تجاهل: " + "، ".join(skipped))

    names = list(files)

    if args.no_gui or (not os.environ.get("DISPLAY")
                       and not os.environ.get("WAYLAND_DISPLAY")):
        run_cli(server, url, names, args.ttl)
        return 0

    try:
        tmpdir = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"),
                              "qr-share")
        os.makedirs(tmpdir, mode=0o700, exist_ok=True)
        png = qr_png(url, os.path.join(tmpdir, "qr-%d.png" % port))
    except Exception as exc:
        server.shutdown()
        show_error("تعذّر توليد رمز QR:\n%s" % exc)
        return 1

    try:
        gui(server, url, names, args.ttl, png)
    except Exception as exc:
        server.shutdown()
        show_error("تعذّر فتح نافذة QR:\n%s\n\nيمكنك استخدام الرابط:\n%s"
                   % (exc, url))
        return 1
    finally:
        try:
            os.unlink(png)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
