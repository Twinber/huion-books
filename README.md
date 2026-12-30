# Huion Books

Estudio web local para la **HUION Note X10** en Linux: sincronización BLE sin nube, render con **grosor por presión** (SVG, PNG con Pillow y PDF multipágina sin ImageMagick), **bandeja de entrada visual** para clasificar páginas en **cuadernos (*books*)**, exportación directa a **Obsidian**, transcripción **OCR pluggable** (Gemini API / Ollama) y copia de seguridad a **Google Drive vía `rclone`**.

Versión actual: **`0.1.6`**.

## Requisitos

- Linux con BlueZ parcheado para el bug de `Exchange MTU Request` duplicado de la X10 (ver `patches/fix-duplicate-mtu-request.patch` en [`Twinber/huion-note-x10-ble`](https://github.com/Twinber/huion-note-x10-ble)).
- Python 3.11+ y `uv`.
- Opcional: `rclone` configurado para copia a Google Drive (`rclone config`).
- Opcional: `GEMINI_API_KEY` (si usas OCR con Gemini) u Ollama con un modelo de visión.

## Instalación y arranque

```bash
git clone https://github.com/Twinber/huion-books.git
cd huion-books
uv sync --extra dev
uv run huion-books doctor
uv run huion-books serve --open
```

La interfaz se abre en `http://127.0.0.1:8765`.

## Instalación como app de escritorio en Ubuntu

Para abrir **Huion Books** desde el menú de aplicaciones y fijarlo en el Dock sin terminal (ventana dedicada en modo `--app` con icono propio):

```bash
./scripts/install-ubuntu.sh
```

- **Por defecto (servicio `systemd --user`):** mantiene el backend local listo en `127.0.0.1:8765`, abre al instante y añade *Reiniciar servicio* en el clic derecho del Dock.
- **Modo bajo demanda (sin servicio residente):** arranca el servidor al abrir la ventana y lo cierra al cerrarla:
  ```bash
  ./scripts/install-ubuntu.sh --on-demand
  # o más adelante:
  huion-books install-desktop --on-demand
  ```
- **Desinstalar integración de escritorio** (conserva tu configuración, base de datos y bóveda de Obsidian):
  ```bash
  huion-books uninstall-desktop
  ```

## CLI

```bash
huion-books launch [--on-demand] [--browser] [--host 127.0.0.1] [--port 8765]
huion-books install-desktop [--on-demand] [--host 127.0.0.1] [--port 8765] [--no-start]
huion-books uninstall-desktop
uv run huion-books serve [--host 127.0.0.1] [--port 8765] [--open]
uv run huion-books doctor
uv run huion-books import /ruta/a/notes-out/
```

## Estructura en Obsidian

Cada cuaderno se guarda dentro de `obsidian_root` (por defecto `~/Obsidian/Cuadernos`, configurable en **Ajustes**):

```text
Cuadernos/
├── _Indice.md
└── mi-cuaderno/
    ├── _Book.md
    ├── mi-cuaderno.pdf
    ├── 001-2026-12-30-titulo-abc123.md
    └── assets/
        ├── 001-2026-12-30-titulo-abc123.svg
        ├── 001-2026-12-30-titulo-abc123.png
        └── 001-2026-12-30-titulo-abc123.json
```

## Seguridad BLE y limpieza de la tableta

- **Sincronizar X10** descarga siempre en modo **no destructivo** (jamás envía `DELETE_PAGE` ni `CLEAR_CACHE`).
- La deduplicación por `SHA-256` evita duplicados si re-sincronizas páginas que aún siguen en la tableta.
- El botón **Limpiar de la X10** solo borra índices ya archivados **y verificados en disco** en un cuaderno de Obsidian, tras confirmación explícita.

## Licencia y atribución

Licencia MIT. El módulo `src/huion_books/ble/` adapta el protocolo BLE offline de [`Reginleif86/huion-note-x10-ble`](https://github.com/Reginleif86/huion-note-x10-ble) (MIT) con los arreglos de Ubuntu/BlueZ 5.85 de [`Twinber/huion-note-x10-ble`](https://github.com/Twinber/huion-note-x10-ble).
