"""Configuration management for Huion Books.

Settings persist as JSON in `~/.config/huion-books/config.json` with optional
overrides from environment variables (`HUION_BOOKS_*` and `GEMINI_API_KEY`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

PaperStyle = Literal["plain", "ruled", "dotted", "grid"]
InkThickness = Literal["fine", "medium", "thick"]
OcrProvider = Literal["none", "gemini", "ollama"]

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "huion-books" / "config.json"


class Settings(BaseModel):
    obsidian_root: str = str(Path.home() / "Obsidian" / "Cuadernos")
    data_dir: str = str(Path.home() / ".local" / "share" / "huion-books")
    tablet_mac: str = ""
    tablet_pin: str = ""
    default_paper: PaperStyle = "dotted"
    ink_thickness: InkThickness = "fine"
    ocr_provider: OcrProvider = "none"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5vl:7b"
    rclone_remote: str = ""
    rclone_auto_sync: bool = False

    def obsidian_path(self) -> Path:
        return Path(os.path.expanduser(self.obsidian_root))

    def data_path(self) -> Path:
        return Path(os.path.expanduser(self.data_root_resolved()))

    def data_root_resolved(self) -> str:
        return os.path.expanduser(self.data_dir)

    def db_path(self) -> Path:
        return self.data_path() / "books.db"

    def inbox_dir(self) -> Path:
        return self.data_path() / "inbox"

    def effective_gemini_key(self) -> str:
        return (self.gemini_api_key or os.getenv("GEMINI_API_KEY", "")).strip()

    def public_dict(self) -> dict:
        """Return settings safe for HTTP responses (never exposes API keys or PIN)."""
        data = self.model_dump()
        data.pop("gemini_api_key", None)
        data.pop("tablet_pin", None)
        data["has_gemini_key"] = bool(self.effective_gemini_key())
        data["has_tablet_pin"] = bool(self.tablet_pin)
        return data


class SettingsUpdate(BaseModel):
    obsidian_root: str | None = None
    data_dir: str | None = None
    tablet_mac: str | None = None
    tablet_pin: str | None = None
    clear_tablet_pin: bool = False
    default_paper: PaperStyle | None = None
    ink_thickness: InkThickness | None = None
    ocr_provider: OcrProvider | None = None
    gemini_api_key: str | None = None
    clear_gemini_key: bool = False
    gemini_model: str | None = None
    ollama_url: str | None = None
    ollama_model: str | None = None
    rclone_remote: str | None = None
    rclone_auto_sync: bool | None = None


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_dotenv_if_present(env_path: Path | None = None) -> None:
    """Load simple KEY=VALUE lines from `.env` without overriding existing env vars."""
    candidates = [env_path] if env_path is not None else [Path.cwd() / ".env"]
    for path in candidates:
        if not path or not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val


def get_config_path() -> Path:
    env_path = os.getenv("HUION_BOOKS_CONFIG")
    return Path(os.path.expanduser(env_path)) if env_path else DEFAULT_CONFIG_PATH


def load_settings(config_path: Path | None = None) -> Settings:
    load_dotenv_if_present()
    path = config_path or get_config_path()
    data: dict = {}
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))

    env_map = {
        "obsidian_root": "HUION_BOOKS_OBSIDIAN_ROOT",
        "data_dir": "HUION_BOOKS_DATA_DIR",
        "tablet_mac": "HUION_BOOKS_TABLET_MAC",
        "tablet_pin": "HUION_BOOKS_TABLET_PIN",
        "default_paper": "HUION_BOOKS_DEFAULT_PAPER",
        "ink_thickness": "HUION_BOOKS_INK_THICKNESS",
        "ocr_provider": "HUION_BOOKS_OCR_PROVIDER",
        "gemini_model": "HUION_BOOKS_GEMINI_MODEL",
        "ollama_url": "HUION_BOOKS_OLLAMA_URL",
        "ollama_model": "HUION_BOOKS_OLLAMA_MODEL",
        "rclone_remote": "HUION_BOOKS_RCLONE_REMOTE",
    }
    for field, env_key in env_map.items():
        if env_key in os.environ and os.environ[env_key] != "":
            data[field] = os.environ[env_key]
    if "HUION_BOOKS_RCLONE_AUTO_SYNC" in os.environ:
        data["rclone_auto_sync"] = _parse_bool(os.environ["HUION_BOOKS_RCLONE_AUTO_SYNC"])
    if not data.get("gemini_api_key") and os.getenv("GEMINI_API_KEY"):
        data["gemini_api_key"] = os.environ["GEMINI_API_KEY"]

    return Settings.model_validate(data)


def save_settings(settings: Settings, config_path: Path | None = None) -> Path:
    path = config_path or get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings.model_dump(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    return path


def apply_settings_update(current: Settings, update: SettingsUpdate) -> Settings:
    data = current.model_dump()
    for field in (
        "obsidian_root",
        "data_dir",
        "tablet_mac",
        "default_paper",
        "ink_thickness",
        "ocr_provider",
        "gemini_model",
        "ollama_url",
        "ollama_model",
        "rclone_remote",
        "rclone_auto_sync",
    ):
        val = getattr(update, field)
        if val is not None:
            data[field] = val.strip() if isinstance(val, str) else val

    if update.clear_gemini_key:
        data["gemini_api_key"] = ""
    elif update.gemini_api_key is not None and update.gemini_api_key.strip() != "":
        data["gemini_api_key"] = update.gemini_api_key.strip()

    if update.clear_tablet_pin:
        data["tablet_pin"] = ""
    elif update.tablet_pin is not None and update.tablet_pin.strip() != "":
        data["tablet_pin"] = update.tablet_pin.strip()

    return Settings.model_validate(data)
