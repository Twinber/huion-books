#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if ! command -v uv >/dev/null 2>&1; then
  echo "error: 'uv' no está instalado en el sistema." >&2
  echo "Instálalo desde https://docs.astral.sh/uv/ y vuelve a ejecutar este script." >&2
  exit 1
fi

echo "Instalando huion-books (editable) desde $REPO_DIR ..."
uv tool install --force --editable "$REPO_DIR"

BIN_PATH="$HOME/.local/bin/huion-books"
if [[ ! -x "$BIN_PATH" ]]; then
  BIN_PATH="$(command -v huion-books || true)"
fi
if [[ -z "$BIN_PATH" ]]; then
  echo "error: no se encontró el ejecutable 'huion-books' tras uv tool install." >&2
  exit 1
fi

"$BIN_PATH" install-desktop "$@"

cat <<EOF

Listo. Busca "Huion Books" en el menú de aplicaciones (tecla Super) y, si quieres,
haz clic derecho -> Fijar en el tablero (Dock).

Cambiar a modo bajo demanda (sin servicio en segundo plano):
  huion-books install-desktop --on-demand

Desinstalar integración de escritorio (conserva config y Obsidian):
  huion-books uninstall-desktop
EOF
