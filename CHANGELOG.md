# Changelog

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
