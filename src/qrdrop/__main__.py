#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
qrdrop — شارك أي ملف عبر الشبكة المحلية برمز QR.

الاستخدام:
    qrdrop FILE [FILE ...]        # يفتح نافذة QR وخادماً محلياً
    qrdrop --no-gui FILE ...      # بلا واجهة (يطبع الرابط ويعمل في الطرفية)
    qrdrop --ttl 3600 FILE ...     # مدة المشاركة بالثواني (افتراضي 7200)

ملاحظة: يُستدعى تلقائياً من قائمة الزر الأيمن في Nautilus عبر
~/.local/share/nautilus/scripts/ (GNOME)
"""

__version__ = "0.3.0"

import argparse
import html
import mimetypes
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# دعم التشغيل كملف مثبت (~/.local/bin) أو كحزمة Python (python -m qrdrop)
_HERE = os.path.dirname(os.path.realpath(__file__))
for _cand in (
    _HERE,  # packaged alongside qrcodegen.py
    os.path.abspath(os.path.join(_HERE, "..", "lib", "qrdrop")),  # ~/.local layout
    os.path.expanduser("~/.local/lib/qrdrop"),
):
    if os.path.isfile(os.path.join(_cand, "qrcodegen.py")) and _cand not in sys.path:
        sys.path.insert(0, _cand)

APP_NAME = "QRDrop"
DEFAULT_TTL = 2 * 60 * 60  # ساعتان
MAX_ZIP_SIZE = 2 * 1024 * 1024 * 1024  # 2 GiB safety cap for folder zipping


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
    server_version = "QRDrop/1.0"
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
<title>QRDrop - ملفات مشتركة</title><style>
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
footer{margin-top:28px;color:#6b7076;font-size:.8rem;direction:ltr;text-align:left}
@media(prefers-color-scheme:light){body{background:#f6f7f9;color:#1b1c1e}
li{background:#fff;border-color:#e3e5e8}li a{color:#0b57d0}.sz,p.sub{color:#5f6368}}
</style></head><body><main>
<h1>QRDrop</h1>
<p class="sub">اضغط على الملف لتحميله مباشرة عبر الشبكة المحلية. / Tap a file to download over local network.</p>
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

    app = Gtk.Application(application_id="io.github.qrdrop.p%d" % os.getpid())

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


def _unique_name(name: str, used: set) -> str:
    base, ext = os.path.splitext(name)
    candidate = name
    i = 2
    while candidate in used:
        candidate = f"{base} ({i}){ext}"
        i += 1
    used.add(candidate)
    return candidate


def _safe_arcname(name: str) -> str:
    # keep zip entries simple and portable
    name = name.replace("\\", "/").strip("/")
    parts = [p for p in name.split("/") if p not in ("", ".", "..")]
    return "/".join(parts) or "shared"


def zip_directory(dir_path: str) -> str:
    """Create a temporary zip for a directory and return its path."""
    root = os.path.abspath(dir_path)
    base = os.path.basename(root.rstrip(os.sep)) or "shared"
    tmpdir = tempfile.mkdtemp(prefix="qrdrop-zip-")
    out = os.path.join(tmpdir, base + ".zip")
    total = 0
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED,
                         allowZip64=True) as zf:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            filenames.sort()
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, root)
                arc = _safe_arcname(os.path.join(base, rel))
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                if not os.path.isfile(full):
                    continue
                total += st.st_size
                if total > MAX_ZIP_SIZE:
                    raise ValueError(
                        "المجلد كبير جداً للضغط التلقائي (الحد 2 GiB). "
                        "Please zip it manually and share the zip file.")
                zf.write(full, arcname=arc)
    return out


def build_manifest(paths, allow_zip=True):
    files = {}
    skipped = []
    seen = set()
    temp_zips = []
    used_names = set()
    for raw in paths:
        p = os.path.abspath(os.path.expanduser(raw))
        if not os.path.exists(p):
            skipped.append(os.path.basename(str(raw)) + " (غير موجود / not found)")
            continue
        real = os.path.realpath(p)
        if real in seen:
            continue
        seen.add(real)
        if os.path.isdir(p):
            if not allow_zip:
                skipped.append(os.path.basename(p) + " (مجلد غير مدعوم / folder not supported)")
                continue
            try:
                zp = zip_directory(p)
            except Exception as exc:
                skipped.append(os.path.basename(p) + f" (zip failed: {exc})")
                continue
            temp_zips.append(zp)
            name = _unique_name(os.path.basename(zp), used_names)
            files[name] = zp
            continue
        name = _unique_name(os.path.basename(p), used_names)
        files[name] = p
    return files, skipped, temp_zips


def cleanup_temp(paths):
    for p in paths:
        try:
            if os.path.isfile(p):
                os.remove(p)
            parent = os.path.dirname(p)
            if parent and os.path.basename(parent).startswith("qrdrop-zip-"):
                try:
                    os.rmdir(parent)
                except OSError:
                    pass
        except OSError:
            pass


def _windows_pythonw() -> str:
    exe = sys.executable
    if os.name != "nt":
        return exe
    # Prefer pythonw.exe to avoid a lingering console window.
    cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return cand if os.path.exists(cand) else exe


def _windows_launch_command() -> tuple[str, str]:
    """Return (command_for_registry, exe_for_shortcut_target) for current install."""
    pythonw = _windows_pythonw()
    # Prefer the qrdrop shim if present (works for pip/pipx installs).
    import shutil
    shim = shutil.which("qrdrop") or shutil.which("qrdrop.exe")
    if shim:
        # Use shim for both context menu and SendTo.
        return f'"{shim}" "%1"', shim
    return f'"{pythonw}" -m qrdrop "%1"', pythonw


def install_windows_integration(remove: bool = False) -> int:
    if os.name != "nt":
        print("Windows integration is only available on Windows.")
        print("On Linux GNOME, use: ./install.sh")
        return 2

    import subprocess  # local import; only used on Windows
    import winreg

    cmd, target_exe = _windows_launch_command()
    pythonw = _windows_pythonw()
    menu_name = "Share with QRDrop"
    sendto_name = "QRDrop.lnk"

    # Per-user, no admin required.
    targets = [
        (winreg.HKEY_CURRENT_USER, r"Software\Classes\*\shell\QRDrop"),
        (winreg.HKEY_CURRENT_USER, r"Software\Classes\Directory\shell\QRDrop"),
    ]

    def delete_tree(root, path):
        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
                # delete subkeys first
                i = 0
                subs = []
                while True:
                    try:
                        subs.append(winreg.EnumKey(k, i))
                        i += 1
                    except OSError:
                        break
            for sub in subs:
                delete_tree(root, path + "\\" + sub)
            winreg.DeleteKey(root, path)
        except FileNotFoundError:
            pass

    # SendTo shortcut (supports multi-select in one invocation).
    appdata = os.environ.get("APPDATA", "")
    sendto = os.path.join(appdata, "Microsoft", "Windows", "SendTo") if appdata else ""
    sendto_path = os.path.join(sendto, sendto_name) if sendto else ""

    if remove:
        for root, path in targets:
            delete_tree(root, path)
        if sendto_path and os.path.exists(sendto_path):
            try:
                os.remove(sendto_path)
            except OSError:
                pass
        print("QRDrop Windows integration removed.")
        return 0

    # Install context menu entries
    for root, path in targets:
        with winreg.CreateKeyEx(root, path, 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, menu_name)
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, pythonw)
            # Keep it simple and visible.
        with winreg.CreateKeyEx(root, path + r"\command", 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, cmd)

    # Install SendTo shortcut for multi-file selection.
    if sendto_path:
        os.makedirs(sendto, exist_ok=True)
        # If target is a .py/exe shim (pipx), no args needed; if pythonw, pass -m qrdrop.
        args = "" if os.path.basename(target_exe).lower().startswith("qrdrop") else "-m qrdrop"
        ps = (
            "$s=(New-Object -COM WScript.Shell).CreateShortcut($env:QRDROP_LNK);"
            "$s.TargetPath=$env:QRDROP_EXE;"
            "$s.Arguments=$env:QRDROP_ARGS;"
            "$s.WorkingDirectory=$env:USERPROFILE;"
            "$s.Description='Share files with QRDrop';"
            "$s.Save()"
        )
        env = os.environ.copy()
        env["QRDROP_LNK"] = sendto_path
        env["QRDROP_EXE"] = target_exe
        env["QRDROP_ARGS"] = args
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
        except Exception as e:
            # Non-fatal: context menu still works.
            print("Warning: could not create SendTo shortcut:", e)

    print("QRDrop Windows integration installed (current user).")
    print(" - Right-click a file/folder -> 'Share with QRDrop'")
    print(" - Send To -> 'QRDrop' (supports multi-select)")
    print()
    print("Notes:")
    print(" - Command: " + cmd)
    print(" - If you move/uninstall QRDrop or Python, run --uninstall-windows then reinstall.")
    return 0


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="qrdrop", description=APP_NAME)
    ap.add_argument("files", nargs="*", help="Files/folders to share")
    ap.add_argument("--version", action="version", version=f"qrdrop {__version__}")
    ap.add_argument("--no-gui", action="store_true", help="Run without GUI (print URL)")
    ap.add_argument("--ttl", type=int, default=DEFAULT_TTL,
                    help="Share duration in seconds (default: 7200)")
    ap.add_argument("--port", type=int, default=0,
                    help="Port to listen on (default: random)")
    ap.add_argument("--bind", default="0.0.0.0",
                    help="Bind address (default: 0.0.0.0)")
    ap.add_argument("--host", default=None,
                    help="Host/IP to show in the URL/QR (default: auto-detect LAN IP)")
    ap.add_argument("--no-zip", action="store_true",
                    help="Do not auto-zip folders; skip them")
    ap.add_argument("--open", action="store_true",
                    help="Open the share URL in the default browser")
    ap.add_argument("--print-qr", action="store_true",
                    help="Print a QR code to the terminal (best-effort)")
    ap.add_argument("--install-windows", action="store_true",
                    help="Install Windows Explorer context-menu + SendTo (current user)")
    ap.add_argument("--uninstall-windows", action="store_true",
                    help="Remove Windows Explorer context-menu + SendTo (current user)")
    return ap.parse_args(argv)


def terminal_qr(text: str) -> str:
    try:
        import qrcodegen  # type: ignore
    except Exception:
        return ""
    qr = qrcodegen.QrCode.encode_text(text, qrcodegen.QrCode.Ecc.MEDIUM)
    size = qr.get_size()
    border = 2
    lines = []
    # two rows per terminal line using half blocks
    for y in range(-border, size + border, 2):
        row = []
        for x in range(-border, size + border):
            top = 0 <= x < size and 0 <= y < size and qr.get_module(x, y)
            bot = 0 <= x < size and 0 <= y + 1 < size and qr.get_module(x, y + 1)
            if top and bot:
                row.append("█")
            elif top and not bot:
                row.append("▀")
            elif (not top) and bot:
                row.append("▄")
            else:
                row.append(" ")
        lines.append("".join(row))
    return "\n".join(lines)


def can_use_gui() -> bool:
    # GTK4 GUI is available on GNOME/Linux; on Windows/macOS it may exist only in special setups.
    # We attempt GUI by default on desktop sessions, but always fall back to terminal mode.
    if sys.platform.startswith("linux"):
        return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    if os.name == "nt" or sys.platform == "darwin":
        # No native GUI implemented yet; use terminal mode by default.
        # (Users can still get a browser-opened page via --open.)
        return False
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def main(argv=None):
    args = parse_args(argv)

    if getattr(args, "install_windows", False):
        return install_windows_integration(remove=False)
    if getattr(args, "uninstall_windows", False):
        return install_windows_integration(remove=True)

    paths = args.files
    if not paths:
        env = os.environ.get("NAUTILUS_SCRIPT_SELECTED_FILE_PATHS", "")
        paths = [x for x in env.splitlines() if x.strip()]
    if not paths:
        show_error("No files selected. / لم يتم اختيار أي ملف.")
        return 2

    files, skipped, temp_zips = build_manifest(paths, allow_zip=not args.no_zip)
    if not files:
        cleanup_temp(temp_zips)
        show_error("No supported files to share. / اختر ملفاً (أو مجلداً) للمشاركة.")
        return 2

    ip = args.host or lan_ip()
    holder = {"base": ""}

    def base_url():
        return holder["base"]

    class BoundShareServer(ShareServer):
        def __init__(self, bind, port, files_map, base_url_getter):
            self.files = files_map
            self.base_url_getter = base_url_getter
            self.last_activity = time.time()
            ThreadingHTTPServer.__init__(self, (bind, port), Handler)

    def start_server(port):
        srv = BoundShareServer(args.bind, port, files, base_url)
        p = srv.server_address[1]
        if len(files) == 1:
            u = "http://%s:%d/%s" % (ip, p, quote(next(iter(files))))
        else:
            u = "http://%s:%d/" % (ip, p)
        holder["base"] = "http://%s:%d/" % (ip, p)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, p, u

    try:
        server, port, url = start_server(args.port)
    except OSError as exc:
        cleanup_temp(temp_zips)
        show_error("Could not start server / تعذّر تشغيل الخادم:\n%s" % exc)
        return 1

    single = len(files) == 1

    if skipped:
        desktop_notify(APP_NAME, "تم تجاهل / skipped: " + "، ".join(skipped))

    names = list(files)
    if args.open:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    qr_text = terminal_qr(url) if (args.print_qr or args.no_gui) else ""

    gui_wanted = (not args.no_gui) and can_use_gui()
    if not gui_wanted:
        if qr_text:
            print(qr_text)
        run_cli(server, url, names, args.ttl)
        cleanup_temp(temp_zips)
        return 0

    try:
        tmpdir = os.path.join(os.environ.get("XDG_RUNTIME_DIR")
                              or tempfile.gettempdir(), "qrdrop")
        os.makedirs(tmpdir, mode=0o700, exist_ok=True)
        png = qr_png(url, os.path.join(tmpdir, "qr-%d.png" % port))
    except Exception as exc:
        server.shutdown()
        cleanup_temp(temp_zips)
        show_error("Could not generate QR / تعذّر توليد رمز QR:\n%s" % exc)
        return 1

    try:
        gui(server, url, names, args.ttl, png)
    except Exception as exc:
        # Fallback: keep server running, show terminal UI
        print("GUI unavailable, falling back to terminal:", exc, file=sys.stderr)
        q = qr_text or terminal_qr(url)
        if q:
            print(q)
        run_cli(server, url, names, args.ttl)
        cleanup_temp(temp_zips)
        return 0
    finally:
        try:
            os.unlink(png)
        except OSError:
            pass
        cleanup_temp(temp_zips)
    return 0


if __name__ == "__main__":
    sys.exit(main())
