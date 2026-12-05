# -*- coding: UTF-8 -*-
# إضافة Nautilus: عنصر "مشاركة عبر QR" مباشرة في قائمة الزر الأيمن.
# تتطلب حزمة nautilus-python (مثبّتة على Fedora 45).
#
# الملف: ~/.local/share/nautilus-python/extensions/qrdrop.py
# بعد الإضافة أعد تشغيل «الملفات»:  nautilus -q

import os
import subprocess

import gi

for _ver in ("4.1", "4.0", "3.0"):
    try:
        gi.require_version("Nautilus", _ver)
        break
    except ValueError:
        continue

from gi.repository import Nautilus, GObject, Gio  # noqa: E402
SCRIPT = os.path.expanduser("~/.local/bin/qrdrop")
LABEL = "مشاركة عبر QR (QRDrop)"
TIP = "QRDrop: مشاركة الملف على الشبكة المحلية برمز QR للتحميل المباشر"


class QRDropExtension(GObject.GObject, Nautilus.MenuProvider):
    """يضيف عنصر قائمة لمشاركة الملفات المحددة عبر QR."""

    def __init__(self):
        GObject.GObject.__init__(self)

    # ------------------------------------------------------------------
    @staticmethod
    def _paths(files):
        paths = []
        for f in files:
            try:
                if f.get_uri_scheme() != "file" or f.is_directory():
                    continue
                loc = f.get_location()
                path = loc.get_path() if loc else None
                if not path:
                    path = Gio.File.new_for_uri(f.get_uri()).get_path()
                if path and os.path.exists(path):
                    paths.append(path)
            except Exception:
                continue
        return paths

    # ------------------------------------------------------------------
    def get_file_items(self, *args):
        # Nautilus 4.x: [files] — و Nautilus 3.x: [window, files]
        files = args[-1]
        paths = self._paths(files)
        if not paths or not os.path.exists(SCRIPT):
            return

        item = Nautilus.MenuItem(
            name="QRDropExtension::Share",
            label=LABEL,
            tip=TIP,
        )
        item.connect("activate", self._activate, paths)
        return (item,)

    # ------------------------------------------------------------------
    def _activate(self, _menu, paths):
        try:
            subprocess.Popen(
                [SCRIPT, *paths],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass
