#!/usr/bin/env bash
set -euo pipefail

# install.sh — تثبيت محلي لمستخدم GNOME/Nautilus (بدون root)
# QRDrop local installer
# Usage: ./install.sh

PREFIX="${HOME}/.local"
BIN_DIR="${PREFIX}/bin"
LIB_DIR="${PREFIX}/lib/qrdrop"
SCRIPT_DIR="${HOME}/.local/share/nautilus/scripts"
EXT_DIR="${HOME}/.local/share/nautilus-python/extensions"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Installing qrdrop ..."
install -Dm755 "${ROOT}/src/qrdrop/__main__.py" "${BIN_DIR}/qrdrop"
install -Dm644 "${ROOT}/src/qrdrop/__init__.py" "${LIB_DIR}/__init__.py"
install -Dm644 "${ROOT}/src/qrdrop/qrcodegen.py" "${LIB_DIR}/qrcodegen.py"

# Nautilus menu integration (both paths for convenience)
install -Dm644 "${ROOT}/integrations/nautilus/qrdrop.py" "${EXT_DIR}/qrdrop.py"
install -Dm755 "${ROOT}/integrations/nautilus-script/Share via QR" "${SCRIPT_DIR}/مشاركة عبر QR"

# Compatibility symlink (old name)
ln -sfn "${BIN_DIR}/qrdrop" "${BIN_DIR}/qr-share"


echo
echo "✓ Installed:"
echo "  ${BIN_DIR}/qrdrop
  ${BIN_DIR}/qr-share (compat symlink)"
echo "  ${EXT_DIR}/qrdrop.py            (direct right-click menu item)"
echo "  ${SCRIPT_DIR}/مشاركة عبر QR  (Scripts menu fallback)"
echo
echo "Next steps:"
echo "  1) Make sure ~/.local/bin is in your PATH."
echo "  2) Restart Nautilus once to load the extension:"
echo "       nautilus -q"
echo "  3) Right-click any file in Files → 'مشاركة عبر QR' (or Scripts → مشاركة عبر QR)."
echo
echo "Dependencies (Fedora/GNOME): python3, gtk4, nautilus-python (for the direct menu item)."
