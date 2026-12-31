"""CLI entrypoint for Huion Books (`serve`, `doctor`, `import`)."""
from __future__ import annotations

import argparse
import json
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

from huion_books.config import load_settings
from huion_books.desktop import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    install_desktop,
    launch_app,
    uninstall_desktop,
)
from huion_books.doctor import run_doctor
from huion_books.store import BookStore


def cmd_serve(args: argparse.Namespace) -> int:
    url = f"http://{args.host}:{args.port}"
    print(f"Huion Books escuchando en {url}")
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run("huion_books.server:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    settings = load_settings()
    report = run_doctor(settings)
    for c in report["checks"]:
        mark = "OK  " if c["ok"] else "WARN"
        print(f"[{mark}] {c['label']}: {c['detail']}")
    return 0 if report["all_core_ok"] else 1


def cmd_import(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = BookStore(settings)
    target = Path(args.path).expanduser()
    if target.is_dir():
        files = sorted(target.glob("*.json"))
    elif target.is_file():
        files = [target]
    else:
        print(f"error: no existe {target}", file=sys.stderr)
        return 1

    created_count = 0
    updated_count = 0
    skipped_count = 0
    for fp in files:
        data = json.loads(fp.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "strokes" not in data:
            continue
        idx = data.get("page") if isinstance(data.get("page"), int) else None
        rec, status = store.ingest_page_with_status(data, source="import", device_page_index=idx)
        if status == "created":
            created_count += 1
            print(f"+ {fp.name} -> Inbox #{rec['id']} ({rec['strokes_count']} trazos)")
        elif status == "updated":
            updated_count += 1
            print(f"~ {fp.name} actualizada (ID #{rec['id']}, {rec['strokes_count']} trazos)")
        else:
            skipped_count += 1
            print(f"= {fp.name} ya existía (ID #{rec['id']})")
    print(f"Importadas: {created_count} nuevas, {updated_count} actualizadas, {skipped_count} duplicadas omitidas.")
    return 0


def cmd_launch(args: argparse.Namespace) -> int:
    return launch_app(
        host=args.host,
        port=args.port,
        on_demand=args.on_demand,
        app_mode=not args.browser,
    )


def cmd_install_desktop(args: argparse.Namespace) -> int:
    result = install_desktop(
        on_demand=args.on_demand,
        host=args.host,
        port=args.port,
        start_service=not args.no_start,
    )
    print(f"Modo: {result['mode']}")
    print(f"Ejecutable: {result['exec_cmd']}")
    print(f"Lanzador: {result['desktop_file']}")
    print(f"Icono: {result['icon_file']}")
    if result["service_file"]:
        estado = "activo" if result["service_active"] else "instalado"
        print(f"Servicio systemd --user: {result['service_file']} ({estado})")
    else:
        print("Servicio systemd --user: desactivado (modo bajo demanda)")
    print(f"Navegador modo app: {result['browser'] or 'no detectado (usará xdg-open)'}")
    return 0


def cmd_uninstall_desktop(_args: argparse.Namespace) -> int:
    result = uninstall_desktop()
    if result["removed"]:
        for item in result["removed"]:
            print(f"- Eliminado: {item}")
    else:
        print("No se encontraron archivos de integración de escritorio.")
    print("Configuración (~/.config/huion-books), base de datos y bóveda Obsidian conservadas.")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from huion_books.mcp_server import run_mcp

    return run_mcp(transport=args.transport, host=args.host, port=args.port)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="huion-books", description="Gestor local de cuadernos para HUION Note X10")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="arranca la interfaz web local")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--open", action="store_true", help="abrir navegador automáticamente")
    s.add_argument("--reload", action="store_true")
    s.set_defaults(func=cmd_serve)

    d = sub.add_parser("doctor", help="comprueba BlueZ, dbus-fast, Obsidian, rclone y OCR")
    d.set_defaults(func=cmd_doctor)

    i = sub.add_parser("import", help="importa un .json o una carpeta de .json a la bandeja")
    i.add_argument("path", help="archivo .json o carpeta (ej. notes-out/)")
    i.set_defaults(func=cmd_import)

    la = sub.add_parser("launch", help="arranca el backend (si hace falta) y abre Huion Books")
    la.add_argument("--host", default=DEFAULT_HOST)
    la.add_argument("--port", type=int, default=DEFAULT_PORT)
    la.add_argument("--on-demand", action="store_true", help="cerrar el servidor al cerrar la ventana")
    la.add_argument("--browser", action="store_true", help="abrir en navegador normal en vez de ventana app")
    la.set_defaults(func=cmd_launch)

    ind = sub.add_parser("install-desktop", help="instala lanzador .desktop, icono y servicio systemd --user")
    ind.add_argument("--on-demand", action="store_true", help="modo bajo demanda sin servicio en segundo plano")
    ind.add_argument("--host", default=DEFAULT_HOST)
    ind.add_argument("--port", type=int, default=DEFAULT_PORT)
    ind.add_argument("--no-start", action="store_true", help="no activar ni reiniciar el servicio tras instalar")
    ind.set_defaults(func=cmd_install_desktop)

    und = sub.add_parser("uninstall-desktop", help="elimina lanzador, icono y servicio systemd --user")
    und.set_defaults(func=cmd_uninstall_desktop)

    mp = sub.add_parser("mcp", help="ejecuta el servidor MCP multimodal para agentes de IA")
    mp.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    mp.add_argument("--host", default=DEFAULT_HOST)
    mp.add_argument("--port", type=int, default=8766)
    mp.set_defaults(func=cmd_mcp)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
