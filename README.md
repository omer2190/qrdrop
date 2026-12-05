# nautilus-qr-share

**Share any local file over your LAN with a QR code — right from GNOME Files (Nautilus).**

**شارك أي ملف على شبكتك المحلية برمز QR — مباشرة من قائمة الزر الأيمن في «الملفات» (Nautilus).**

> Right-click a file → **Share via QR** → scan the QR with your phone → download. No cloud, no account, no cables.

![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Linux%20%2F%20GNOME-blue)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)

---

## Features / المميزات

- **One click**: right-click a file in Nautilus and choose *Share via QR* (مشاركة عبر QR).
- **QR code window** (GTK4) with the link and a **Copy link** button.
- **Direct download** over your local network (HTTP). Works with any phone browser/camera.
- **Multiple files**: select several files and get a small download page.
- **Arabic/Unicode filenames** handled correctly.
- **Resumable downloads** (HTTP Range) for large files.
- **Safe by default**: serves only the files you selected (no directory listing of your disk), random port, auto-stops after 2 hours, bind on LAN.
- **No external Python dependencies**: stdlib + system GTK4 + a bundled single-file QR generator (MIT).

---

## How it works

1. Select one or more files in **Files** (Nautilus).
2. Right-click → **مشاركة عبر QR** / *Share via QR*.
3. A window shows a QR code and the local URL (e.g. `http://192.168.x.x:PORT/file`).
4. Scan the QR with your phone (same Wi-Fi/LAN) to download the file directly.
5. Close the window or press **Stop sharing** to end it. Sharing also auto-stops after 2 hours.

> The phone and the computer must be on the same local network.

---

## Requirements

- Linux with **GNOME / Nautilus** (tested on Fedora 45, GNOME 51, Nautilus 51, Wayland).
- **Python 3.10+**
- **GTK4** (`python3-gobject`, `gtk4`) — present by default on GNOME desktops.
- **nautilus-python** (`nautilus-python` / `python3-nautilus`) — for the direct right-click menu item.  
  (The *Scripts* menu fallback works without it.)

Fedora:
```bash
sudo dnf install python3-gobject gtk4 nautilus-python
```

Ubuntu/Debian:
```bash
sudo apt install python3-gi gir1.2-gtk-4.0 python3-nautilus
```

> Firewall: the tool listens on a random port in the `1025-65535` range. On Fedora this range is already allowed by default in the `FedoraWorkstation` zone. If your firewall blocks it, allow a port/range for your local network.

---

## Install (local, no root)

```bash
git clone https://github.com/omer2190/nautilus-qr-share.git
cd nautilus-qr-share
./install.sh
```

Then restart Files once to load the extension:

```bash
nautilus -q
```

Open Files and right-click any file → you should see **مشاركة عبر QR**.

### Install via pip/pipx (CLI + library)

```bash
pipx install git+https://github.com/omer2190/nautilus-qr-share.git
# or:
pip install --user git+https://github.com/omer2190/nautilus-qr-share.git
```

This installs the `qr-share` command. To also get the Nautilus right-click menu item, run `./install.sh` from the repo (or copy `integrations/nautilus/qr-share.py` to `~/.local/share/nautilus-python/extensions/` and restart Nautilus).

---

## Command line

```bash
qr-share /path/to/file                 # open QR window
qr-share file1.zip photo.png           # multiple files (download page)
qr-share --no-gui /path/to/file        # print the link, no window
qr-share --ttl 600 /path/to/file       # auto-stop after 10 minutes (default 7200)
```

---

## Uninstall

```bash
./uninstall.sh
# or manually:
rm -f  ~/.local/bin/qr-share
rm -rf ~/.local/lib/qrshare
rm -f  ~/.local/share/nautilus-python/extensions/qr-share.py
rm -f  ~/.local/share/nautilus/scripts/"مشاركة عبر QR"
nautilus -q
```

---

## Security notes

- Shares **only the selected files**, never a whole folder listing.
- Serves on `0.0.0.0` with a **random high port**; anyone on the same LAN with the link can download while it is active. Treat the link like a temporary secret.
- **Auto-stops** after the TTL (default 2 hours). Closing the window stops it immediately.
- No upload, no cloud, no telemetry.
- For public/untrusted networks, stop sharing as soon as you finish.

---

## Limitations / roadmap

- [ ] Folders (currently files only) — planned via on-the-fly ZIP.
- [ ] Port/bind options in the UI.
- [ ] Dolphin (KDE) / Nemo / Caja service-menu integrations.
- [ ] RPM / COPR package for Fedora.
- [ ] Optional password / one-time link.

Contributions are welcome.

---

## Project layout

```text
src/qrshare/                 # the app (python -m qrshare / qr-share)
  __main__.py                # HTTP server + GTK4 window
  qrcodegen.py               # QR generator (bundled, MIT, see below)
integrations/
  nautilus/qr-share.py       # Nautilus (nautilus-python) extension
  nautilus-script/Share via QR  # Nautilus Scripts fallback
install.sh / uninstall.sh
```

---

## License & credits

- This project is licensed under the **MIT License** — see [LICENSE](LICENSE).
- QR generation uses [QR Code generator library](https://www.nayuki.io/page/qr-code-generator-library) by Project Nayuki, bundled as `src/qrshare/qrcodegen.py` (MIT License, (c) Project Nayuki).

---

## بالعربي (مختصر)

أداة تضيف خيار **«مشاركة عبر QR»** في قائمة الزر الأيمن بمدير الملفات GNOME. تختار ملفاً → تظهر نافذة برمز QR → يمسحه الهاتف فيحمّل الملف مباشرة عبر الشبكة المحلية (بدون إنترنت/سحابة). الإيقاف بزر أو بإغلاق النافذة، وتتوقف تلقائياً بعد ساعتين.

التثبيت:
```bash
git clone https://github.com/omer2190/nautilus-qr-share.git
cd nautilus-qr-share
./install.sh
nautilus -q
```
