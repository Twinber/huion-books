# Changelog

## 0.2.0 — 2026-12-31

- Nuevo **servidor MCP multimodal** (`huion-books mcp`, soportando `stdio` y `streamable-http`) en `src/huion_books/mcp_server.py` con 6 herramientas no destructivas: `list_books`, `list_pages`, `search_pages`, `get_page` (incluyendo imagen PNG como `ImageContent` para esquemas y garabatos), `transcribe_page` y `update_page_notes`.
- Nuevos helpers en `BookStore`: `resolve_book`, `list_recent_pages` y `search_pages` (búsqueda segura con escape `LIKE`).
- Añadida dependencia `mcp>=2.0` (`MCPServer`) y documentación de integración MCP en `README.md`.

## 0.1.9 — 2026-12-30

- Actualización incremental de páginas: si sigues escribiendo en la misma página de la X10 después de sincronizarla, `ingest_page_with_status` detecta que los trazos previos son prefijo exacto de los nuevos y **actualiza la página existente en su sitio** (tanto en Bandeja de entrada como en cuadernos ya archivados en Obsidian, reconstruyendo SVG, PNG, nota y PDF sin perder título, etiquetas ni notas).
- Los snapshots más antiguos que son subconjunto estricto de una página ya guardada se omiten como duplicados; si los trazos no coinciden por prefijo (p. ej. tras limpiar la tableta fuera de la app), se crea una página nueva sin sobrescribir la anterior.
- API (`/api/sync/ble`, `/api/sync/import`, `/api/sync/import-dir`), CLI `import` y notificaciones de la UI informan ahora de `updated_count` (y disparan auto-sync a Drive si se actualiza una página archivada).

## 0.1.8 — 2026-12-30

- Calibrado el grosor de tinta por defecto a estilo **bolígrafo fino** (`fine`: `0.65 → 2.0 px`, curva `norm ** 1.15`; trazo mediano ~1,59 px en lugar de 3,54 px sobre lienzo de 900 px).
- Añadido selector **Grosor de tinta** en Ajustes (`fine` *Fino — bolígrafo*, `medium` *Medio — gel*, `thick` *Grueso — rotulador*) con `HUION_BOOKS_INK_THICKNESS`.
- Al cambiar `ink_thickness` en `PUT /api/settings`, se re-renderizan automáticamente todas las páginas de bandeja y cuadernos (y sus `.pdf` en Obsidian) y se refresca la vista al instante.

## 0.1.7 — 2026-12-30

- Corregido el icono en el Dock de Ubuntu/GNOME bajo Wayland: `huion-books launch` abre `/huion-books` y el `.desktop` usa el `StartupWMClass` real que emite Chrome/Chromium en Wayland (`chrome-127.0.0.1__huion-books-Default`), más ruta absoluta en `Icon=`.
- Añadidas las rutas `/huion-books` y `/huion-books/` en FastAPI para servir la misma SPA sin colisionar con otras apps en `127.0.0.1`.
- `install-desktop` solo ejecuta `gtk-update-icon-cache` cuando existe `index.theme` en `~/.local/share/icons/hicolor/`, evitando generar una caché vacía inválida.

## 0.1.6 — 2026-12-30

- Integración nativa como app de escritorio en Ubuntu/GNOME (`src/huion_books/desktop.py`, `src/huion_books/__main__.py`, icono SVG propio `static/icon.svg` y script `scripts/install-ubuntu.sh`).
- Nuevos comandos CLI: `huion-books launch [--on-demand] [--browser]`, `huion-books install-desktop [--on-demand]` y `huion-books uninstall-desktop`.
- Soporte para ambos modos: servicio `systemd --user` en segundo plano (por defecto, con acción *Reiniciar servicio*) y modo bajo demanda (`--on-demand`, apaga el servidor al cerrar la ventana dedicada `--app` de Chrome/Chromium).

## 0.1.5 — 2026-12-30

- Cambiado modelo Gemini por defecto de `gemini-3.8-flash` a **`gemini-3.5-flash-lite`** (respuesta ~1,3 s/página en OCR manuscrito; `gemini-3.8-flash` y el resto de modelos detectados siguen seleccionables desde Ajustes).

## 0.1.4 — 2026-12-30

- Actualizado modelo Gemini por defecto de `gemini-2.5-flash` (deprecado) a **`gemini-3.8-flash`**.
- Añadida detección dinámica de modelos de Gemini API (`POST /api/ocr/gemini-models` con cabecera `x-goog-api-key`, sin exponer la clave en URL), selector desplegable y botón **Detectar modelos** en Ajustes.
- `transcribe_image` envía ahora la clave de Gemini por cabecera `x-goog-api-key`.

## 0.1.3 — 2026-12-30

- Detección automática de modelos disponibles en Ollama (`GET /api/ocr/ollama-models`): selector desplegable en Ajustes con botón **Detectar modelos**, tamaño en GB y verificación real en `doctor`.
- OCR con Ollama: timeout ampliado a 300 s para CPU, envío de `think: false` (con reintento automático sin `think` si el modelo no lo soporta).

## 0.1.2 — 2026-12-30

- Añadido piloto luminoso verde/gris en la barra lateral (`#tablet-status-pill`) con lectura en tiempo real del estado Bluetooth de la HUION Note X10 y porcentaje de batería (`GET /api/tablet/status`, consulta pasiva a caché de BlueZ cada 4 s y al hacer clic).

## 0.1.1 — 2026-12-30

- Añadido botón directo **Borrar** y **↩ Devolver a Bandeja** en cada tarjeta de página de un cuaderno (y **Borrar** en Bandeja de entrada).
- `BookStore.delete_page` y el nuevo `BookStore.unfile_page` (`POST /api/pages/{id}/unfile`, y soporte `unfile` en `PATCH /api/pages/{id}`) renumeran automáticamente `1..N` las páginas restantes en Obsidian (renombrando `.md`/assets sin huérfanos) y regeneran `_Book.md`, `<book>.pdf` e `_Indice.md`.
- Borrar la última página de un cuaderno elimina el PDF antiguo del cuaderno.

## 0.1.0 — 2026-12-30

- Primera versión funcional de **Huion Books**.
- **BLE autocontenido** (`src/huion_books/ble/`): fds crudos (`AcquireNotify` + `StartNotify(FFE2)` + `AcquireWrite`), agente Bluetooth temporal `NoInputNoOutput`, soporte `CURRENT_PAGE (0x85)`, tolerancia a ausencia de challenge `VERIFY_CONNECT (0x81)`, sincronización siempre no destructiva y limpieza explícita solo de páginas archivadas y verificadas en Obsidian.
- **Render mejorado sin ImageMagick**: SVG con grosor variable por presión y plantillas de papel (`plain`, `ruled`, `dotted`, `grid`), PNG supersampleado con Pillow y PDF multipágina por cuaderno.
- **Almacén SQLite WAL + escritor Obsidian**: bandeja de entrada con deduplicación SHA-256, cuadernos con reordenación, frontmatter YAML, `_Book.md`, `<book>.pdf` y `_Indice.md`.
- **OCR pluggable**: desactivado por defecto (`none`), Gemini API (`gemini`) y Ollama (`ollama`).
- **Google Drive vía `rclone`**: estado, listado de remotes y `rclone copy` seguro (manual o automático al archivar/editar).
- **Interfaz web FastAPI** + CLI (`serve`, `doctor`, `import`).
