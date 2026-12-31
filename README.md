# Huion Books

Estudio web local para la **HUION Note X10** en Linux: sincronización BLE sin nube, render con **grosor por presión** (SVG, PNG con Pillow y PDF multipágina sin ImageMagick), **bandeja de entrada visual** para clasificar páginas en **cuadernos (*books*)**, exportación directa a **Obsidian**, transcripción **OCR pluggable** (Gemini API / Ollama) y copia de seguridad a **Google Drive vía `rclone`**.

Versión actual: **`0.2.0`**.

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

## Servidor MCP para agentes de IA

`huion-books mcp` expone un servidor **MCP multimodal** (`stdio` por defecto, o `--transport streamable-http --port 8766`) para que Antigravity, Claude Code, OpenCode, Cursor o cualquier otro agente pueda consultar tus cuadernos, leer texto **y ver la imagen PNG real** de tus esquemas/garabatos manuscritos:

- `list_books` — lista cuadernos, contador de páginas y total en Bandeja.
- `list_pages(book?, inbox_only?, limit?)` — lista páginas recientes, de la Bandeja o de un cuaderno (por ID, nombre o slug).
- `search_pages(query, book?, limit?)` — busca texto en título, OCR, notas, etiquetas y cuaderno.
- `get_page(page_id?, latest?, book?, include_image=true, max_image_px=1400)` — devuelve metadatos, OCR, notas y el **PNG real** como `ImageContent`.
- `transcribe_page(page_id, force?)` — ejecuta el OCR configurado sobre la página y guarda el resultado en Obsidian.
- `update_page_notes(page_id, notes?, append_notes?, title?, tags?)` — actualiza o añade notas desarrolladas (p. ej. especificaciones a partir de un diagrama) sin borrar nada destructivamente.

Configuración típica para clientes MCP (`stdio`):

```json
{
  "mcpServers": {
    "huion-books": {
      "command": "huion-books",
      "args": ["mcp"]
    }
  }
}
```

## CLI

```bash
huion-books mcp [--transport stdio|streamable-http] [--host 127.0.0.1] [--port 8766]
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
