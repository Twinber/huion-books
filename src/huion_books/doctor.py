"""System health checks for Huion Books (`doctor`)."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

from huion_books.config import Settings
from huion_books.drive_sync import rclone_status


def _check_bluez_patch() -> dict:
    bt_bin = Path("/usr/libexec/bluetooth/bluetoothd")
    if not bt_bin.is_file():
        return {"ok": False, "label": "BlueZ bluetoothd", "detail": "No se encontró /usr/libexec/bluetooth/bluetoothd"}
    try:
        out = subprocess.check_output(["strings", str(bt_bin)], text=True, stderr=subprocess.DEVNULL, timeout=5)
        patched = "dropping duplicate" in out
    except (subprocess.SubprocessError, OSError):
        patched = False
    return {
        "ok": patched,
        "label": "Parche BlueZ ATT/MTU",
        "detail": (
            "Activo (`dropping duplicate` detectado en bluetoothd)."
            if patched
            else "NO detectado — la HUION Note X10 puede cortarse cada ~2,5–4 s."
        ),
    }


def _check_bluetooth_service() -> dict:
    if not shutil.which("systemctl"):
        return {"ok": False, "label": "Servicio Bluetooth", "detail": "systemctl no disponible"}
    proc = subprocess.run(["systemctl", "is-active", "bluetooth"], capture_output=True, text=True)
    active = proc.stdout.strip() == "active"
    return {
        "ok": active,
        "label": "Servicio Bluetooth",
        "detail": "active" if active else (proc.stdout.strip() or "inactive"),
    }


def run_doctor(settings: Settings) -> dict:
    dbus_ok = importlib.util.find_spec("dbus_fast") is not None
    obsidian_parent = settings.obsidian_path().parent
    drive = rclone_status(settings)
    if settings.ocr_provider == "ollama":
        base = settings.ollama_url.rstrip("/")
        installed: list[str] | None = None
        try:
            with urllib.request.urlopen(f"{base}/api/tags", timeout=2) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                installed = [m.get("name", "") for m in (data.get("models") or []) if m.get("name")]
        except Exception as exc:
            ocr_detail = f"Ollama no responde en {base}: {exc}"
            ocr_ok = False
        else:
            if settings.ollama_model in installed:
                ocr_detail = f"Ollama ({settings.ollama_model}) listo en {base} ({len(installed)} modelo(s))."
                ocr_ok = True
            else:
                avail = ", ".join(installed) if installed else "ninguno"
                ocr_detail = f"'{settings.ollama_model}' no está instalado en {base} (disponibles: {avail})."
                ocr_ok = False
    elif settings.ocr_provider == "gemini":
        ocr_ok = bool(settings.effective_gemini_key())
        ocr_detail = (
            f"Gemini ({settings.gemini_model}) listo."
            if ocr_ok
            else "Gemini seleccionado pero falta GEMINI_API_KEY."
        )
    else:
        ocr_detail = "Desactivado (puedes elegir Gemini API u Ollama en Ajustes)."
        ocr_ok = True

    checks = [
        _check_bluetooth_service(),
        _check_bluez_patch(),
        {
            "ok": dbus_ok,
            "label": "dbus-fast",
            "detail": "Instalado" if dbus_ok else "Falta dbus-fast",
        },
        {
            "ok": obsidian_parent.is_dir(),
            "label": "Bóveda Obsidian",
            "detail": f"Destino: {settings.obsidian_path()}"
            + ("" if obsidian_parent.is_dir() else " (la carpeta padre aún no existe)"),
        },
        {
            "ok": drive["ready"],
            "label": "Google Drive (rclone)",
            "detail": drive["message"],
        },
        {
            "ok": ocr_ok,
            "label": "OCR manuscrito",
            "detail": ocr_detail,
        },
    ]
    return {"checks": checks, "all_core_ok": all(c["ok"] for c in checks[:4])}
