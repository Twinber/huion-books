"""Google Drive backup via `rclone copy` (safe, never deletes remote files)."""
from __future__ import annotations

import shutil
import subprocess
from datetime import datetime, timezone

from huion_books.config import Settings


def rclone_status(settings: Settings) -> dict:
    exe = shutil.which("rclone")
    if not exe:
        return {
            "installed": False,
            "remotes": [],
            "configured_remote": settings.rclone_remote,
            "ready": False,
            "message": "rclone no está instalado en el sistema.",
        }
    try:
        out = subprocess.check_output([exe, "listremotes"], text=True, stderr=subprocess.DEVNULL, timeout=5)
        remotes = [line.strip() for line in out.splitlines() if line.strip()]
    except (subprocess.SubprocessError, OSError):
        remotes = []

    target = settings.rclone_remote.strip()
    remote_prefix = target.split(":", 1)[0] + ":" if ":" in target else ""
    ready = bool(target and remote_prefix in remotes)
    if not target:
        msg = "Configura el destino rclone en Ajustes (ej. gdrive:HuionBooks)."
    elif not remotes:
        msg = "rclone está instalado pero aún no tiene remotes configurados (`rclone config`)."
    elif remote_prefix not in remotes:
        msg = f"El remote '{remote_prefix}' no existe en rclone ({', '.join(remotes)})."
    else:
        msg = f"Listo para sincronizar hacia {target}."
    return {
        "installed": True,
        "remotes": remotes,
        "configured_remote": target,
        "ready": ready,
        "message": msg,
    }


def sync_to_drive(settings: Settings) -> dict:
    status = rclone_status(settings)
    if not status["ready"]:
        return {
            "ok": False,
            "status": status,
            "output": status["message"],
            "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        }
    src = settings.obsidian_path()
    src.mkdir(parents=True, exist_ok=True)
    cmd = [
        "rclone",
        "copy",
        str(src),
        settings.rclone_remote.strip(),
        "--stats-one-line",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    output = (proc.stdout + "\n" + proc.stderr).strip()
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "status": status,
        "output": output or ("Sincronización completada." if proc.returncode == 0 else "Error en rclone."),
        "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    }
