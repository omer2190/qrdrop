#!/usr/bin/env bash
set -euo pipefail

PREFIX="${HOME}/.local"
echo "==> Uninstalling qrdrop ..."
rm -f  "${PREFIX}/bin/qrdrop"
rm -f  "${PREFIX}/bin/qr-share"
rm -rf "${PREFIX}/lib/qrdrop"
rm -rf "${PREFIX}/lib/qrshare"
rm -f  "${HOME}/.local/share/nautilus-python/extensions/qrdrop.py"
rm -f  "${HOME}/.local/share/nautilus-python/extensions/qr-share.py"
rm -rf "${HOME}/.local/share/nautilus-python/extensions/__pycache__"
rm -f  "${HOME}/.local/share/nautilus/scripts/مشاركة عبر QR"
rm -f  "${HOME}/.local/share/nautilus/scripts/Share via QR"
echo "✓ Removed."
echo "Restart Nautilus to unload the extension: nautilus -q"
