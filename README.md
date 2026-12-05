# QRDrop

**Drop any file to a nearby device by scanning a QR code.**
**أسقط أي ملف إلى جهاز قريب بمسح رمز QR.**

> Right-click a file → **QRDrop** → scan → download. No cloud, no account, no cables.

![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20Windows%20(planned)%20%7C%20macOS%20(planned)-blue)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)

QRDrop is a small, open-source, cross-platform tool for **local network file sharing**. The first release targets **GNOME/Nautilus on Linux** (right-click menu). The goal is to support **Windows, macOS, and more Linux desktops** with the same simple flow.

---

## Features / المميزات

- **One click (GNOME Files/Nautilus):** right-click a file and choose *مشاركة عبر QR*.
- **QR code window** (GTK4) with the link and a **Copy link** button.
- **Direct download** over your local network (HTTP). Works with any phone browser/camera.
- **Multiple files:** select several files and get a small download page.
- **Arabic/Unicode filenames** handled correctly.
- **Resumable downloads** (HTTP Range) for large files.
- **Safe by default:** serves only the files you selected, random port, auto-stops after 2 hours.
- **No external Python dependencies:** stdlib + system GTK4 + a bundled single-file QR generator (MIT).

---

## How it works

1. Select one or more files.
2. Right-click → **مشاركة عبر QR** (or run `qrdrop <file>`).
3. A window shows a QR code and a local URL like `http://192.168.x.x:PORT/file`.
4. Scan the QR with your phone (same Wi-Fi/LAN) to download directly.
5. Close the window or press **Stop sharing** to end it (auto-stops after 2 hours).

> The phone and the computer must be on the same local network.

---

## Requirements (v0.1, Linux / GNOME)

- Linux with **GNOME / Nautilus** (tested on Fedora 45, GNOME 51, Wayland).
- **Python 3.10+**
- **GTK4** (`python3-gobject`, `gtk4`)
- **nautilus-python** (for the direct right-click menu item; the Scripts menu works without it)

Fedora:
```bash
sudo dnf install python3-gobject gtk4 nautilus-python
```

Ubuntu/Debian:
```bash
sudo apt install python3-gi gir1.2-gtk-4.0 python3-nautilus
```

> Firewall: QRDrop listens on a random port in `1025-65535`. On Fedora (`FedoraWorkstation`) this range is allowed by default. If your firewall blocks it, allow the range on your local network.

---

## Install (local, no root) — GNOME

```bash
git clone https://github.com/omer2190/qrdrop.git
cd qrdrop
./install.sh
nautilus -q
```

Then right-click any file in Files → **مشاركة عبر QR**.

### Install the CLI with pip/pipx

```bash
pipx install git+https://github.com/omer2190/qrdrop.git
# or
pip install --user git+https://github.com/omer2190/qrdrop.git
```

This installs the `qrdrop` command. To also get the Nautilus right-click menu item, run `./install.sh` (or copy `integrations/nautilus/qrdrop.py` to `~/.local/share/nautilus-python/extensions/` and restart Nautilus).

---

## Command line

```bash
qrdrop /path/to/file                 # open QR window
qrdrop file1.zip photo.png           # multiple files (download page)
qrdrop --no-gui /path/to/file        # print the link, no window
qrdrop --ttl 600 /path/to/file       # auto-stop after 10 minutes (default 7200)
```

---

## Uninstall

```bash
./uninstall.sh
# or manually:
rm -f  ~/.local/bin/qrdrop ~/.local/bin/qr-share
rm -rf ~/.local/lib/qrdrop
rm -f  ~/.local/share/nautilus-python/extensions/qrdrop.py
rm -f  ~/.local/share/nautilus/scripts/"مشاركة عبر QR"
nautilus -q
```

---

## Security notes

- Shares **only the selected files**, never a whole folder listing.
- Binds on the LAN with a **random high port**; anyone on the same LAN with the link can download while it is active. Treat the link like a temporary secret.
- **Auto-stops** after the TTL (default 2 hours). Closing the window stops it immediately.
- No upload, no cloud, no telemetry.
- On public/untrusted networks, stop sharing as soon as you finish.

---

## Roadmap

- [ ] Windows support (context menu + tray/window).
- [ ] macOS support.
- [ ] More Linux desktops: Dolphin (KDE), Nemo, Caja.
- [ ] Share folders (on-the-fly ZIP).
- [ ] Port/bind options in the UI.
- [ ] RPM / COPR / packaging.
- [ ] Optional password / one-time link.

Contributions are welcome — the goal is a simple, trustworthy, cross-platform QR file drop.

---

## Project layout

```text
src/qrdrop/                  # the app (python -m qrdrop / qrdrop)
  __main__.py                # HTTP server + GTK4 window
  qrcodegen.py               # QR generator (bundled, MIT, see below)
integrations/
  nautilus/qrdrop.py         # Nautilus (nautilus-python) extension
  nautilus-script/Share via QR  # Nautilus Scripts fallback
install.sh / uninstall.sh
```

---

## License & credits

- This project is licensed under the **MIT License** — see [LICENSE](LICENSE).
- QR generation uses [QR Code generator library](https://www.nayuki.io/page/qr-code-generator-library) by Project Nayuki, bundled as `src/qrdrop/qrcodegen.py` (MIT License, (c) Project Nayuki).

---

## بالعربي (مختصر)

**QRDrop** أداة مفتوحة المصدر لمشاركة الملفات على الشبكة المحلية عبر رمز QR: تختار ملفاً → يظهر رمز QR → يمسحه الهاتف فيحمّل الملف مباشرة (بدون سحابة/إنترنت). الإصدار الأول يدعم GNOME/Nautilus على لينكس، والخطة دعم ويندوز وmacOS وبقية بيئات لينكس.

```bash
git clone https://github.com/omer2190/qrdrop.git
cd qrdrop
./install.sh
nautilus -q
```
