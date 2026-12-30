"""Ubuntu/XDG desktop app integration for Huion Books (service & on-demand modes)."""
from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Literal

import httpx

APP_ID = "huion-books"
APP_PATH = "/huion-books"
SERVICE_NAME = "huion-books.service"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
CHROMIUM_CANDIDATES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "brave-browser",
    "microsoft-edge",
)
ICON_SOURCE = Path(__file__).parent / "static" / "icon.svg"


def _data_home(xdg_data_home: Path | None = None) -> Path:
    if xdg_data_home is not None:
        return xdg_data_home
    env = os.environ.get("XDG_DATA_HOME")
    return Path(env) if env else Path.home() / ".local" / "share"


def _config_home(xdg_config_home: Path | None = None) -> Path:
    if xdg_config_home is not None:
        return xdg_config_home
    env = os.environ.get("XDG_CONFIG_HOME")
    return Path(env) if env else Path.home() / ".config"


def desktop_entry_path(xdg_data_home: Path | None = None) -> Path:
    return _data_home(xdg_data_home) / "applications" / f"{APP_ID}.desktop"


def icon_dest_path(xdg_data_home: Path | None = None) -> Path:
    return _data_home(xdg_data_home) / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"


def systemd_unit_path(xdg_config_home: Path | None = None) -> Path:
    return _config_home(xdg_config_home) / "systemd" / "user" / SERVICE_NAME


def browser_profile_dir(xdg_data_home: Path | None = None) -> Path:
    return _data_home(xdg_data_home) / APP_ID / "browser-profile"


def server_log_path(xdg_data_home: Path | None = None) -> Path:
    return _data_home(xdg_data_home) / APP_ID / "server.log"


def resolve_executable() -> str:
    """Resolve an absolute command string suitable for .desktop and systemd."""
    found = shutil.which(APP_ID)
    if found:
        return str(Path(found).resolve())
    sibling = Path(sys.executable).parent / APP_ID
    if sibling.is_file() and os.access(sibling, os.X_OK):
        return str(sibling)
    return f"{sys.executable} -m huion_books"


def render_systemd_unit(
    exec_cmd: str,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
) -> str:
    return "\n".join(
        [
            "[Unit]",
            "Description=Huion Books local studio server",
            "After=network.target bluetooth.target",
            "",
            "[Service]",
            "Type=simple",
            f"ExecStart={exec_cmd} serve --host {host} --port {port}",
            "Restart=on-failure",
            "RestartSec=3",
            "Environment=PYTHONUNBUFFERED=1",
            "Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


def chromium_app_wm_class(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    path: str = APP_PATH,
) -> str:
    """Return the Wayland app_id / WM_CLASS Chromium emits for `--app=http://host:port/path`."""
    _ = port
    normalized_path = path if path.startswith("/") else f"/{path}"
    safe_path = normalized_path.replace("/", "_")
    return f"chrome-{host}_{safe_path}-Default"


def render_desktop_entry(
    exec_cmd: str,
    mode: Literal["service", "on-demand"] = "service",
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    icon: str | None = None,
    wm_class: str | None = None,
) -> str:
    on_demand_flag = " --on-demand" if mode == "on-demand" else ""
    actions = "OpenBrowser;RestartService;" if mode == "service" else "OpenBrowser;"
    icon_value = icon or APP_ID
    wm_class_value = wm_class or chromium_app_wm_class(host, port)
    lines = [
        "[Desktop Entry]",
        "Version=1.0",
        "Type=Application",
        "Name=Huion Books",
        "GenericName=Cuadernos HUION Note X10",
        "Comment=Cuadernos offline para HUION Note X10",
        f"Exec={exec_cmd} launch{on_demand_flag} --host {host} --port {port}",
        f"Icon={icon_value}",
        "Terminal=false",
        "Categories=Office;Graphics;Utility;",
        "Keywords=Huion;Note;X10;Obsidian;Cuadernos;BLE;",
        "StartupNotify=true",
        f"StartupWMClass={wm_class_value}",
        f"Actions={actions}",
        "",
        "[Desktop Action OpenBrowser]",
        "Name=Abrir en navegador",
        f"Exec={exec_cmd} launch{on_demand_flag} --browser --host {host} --port {port}",
    ]
    if mode == "service":
        lines.extend(
            [
                "",
                "[Desktop Action RestartService]",
                "Name=Reiniciar servicio",
                f"Exec=systemctl --user restart {SERVICE_NAME}",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def find_app_browser() -> str | None:
    for candidate in CHROMIUM_CANDIDATES:
        found = shutil.which(candidate)
        if found:
            return found
    return None


def build_browser_command(
    url: str,
    *,
    app_mode: bool = True,
    profile_dir: Path | None = None,
    browser_bin: str | None = None,
) -> list[str]:
    browser = browser_bin if browser_bin is not None else (find_app_browser() if app_mode else None)
    if app_mode and browser:
        profile = profile_dir or browser_profile_dir()
        return [
            browser,
            f"--app={url}",
            f"--user-data-dir={profile}",
            f"--class={APP_ID}",
            f"--name={APP_ID}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--window-size=1320,860",
        ]
    xdg_open = shutil.which("xdg-open")
    if xdg_open:
        return [xdg_open, url]
    return []


def is_server_healthy(host: str, port: int, timeout: float = 0.8) -> bool:
    url = f"http://{host}:{port}/api/health"
    try:
        resp = httpx.get(url, timeout=timeout)
        return resp.status_code == 200 and bool(resp.json().get("ok"))
    except Exception:
        return False


def wait_for_server(
    host: str,
    port: int,
    timeout: float = 12.0,
    poll_interval: float = 0.2,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_server_healthy(host, port, timeout=0.6):
            return True
        time.sleep(poll_interval)
    return False


def systemd_user_available() -> bool:
    if not shutil.which("systemctl"):
        return False
    try:
        res = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def _spawn_server(
    host: str,
    port: int,
    *,
    detached: bool,
    log_path: Path,
) -> subprocess.Popen[bytes]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [*shlex.split(resolve_executable()), "serve", "--host", host, "--port", str(port)]
    log_file = log_path.open("ab")
    try:
        return subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=detached,
        )
    finally:
        log_file.close()


def _terminate_process(proc: subprocess.Popen[bytes], grace: float = 5.0) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=grace)
    except Exception:
        pass


def _open_url_detached(url: str, *, app_mode: bool, profile_dir: Path) -> None:
    if app_mode:
        profile_dir.mkdir(parents=True, exist_ok=True)
    cmd = build_browser_command(url, app_mode=app_mode, profile_dir=profile_dir)
    if cmd:
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    else:
        webbrowser.open(url)


def launch_app(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    on_demand: bool = False,
    app_mode: bool = True,
    wait_timeout: float = 12.0,
) -> int:
    url = f"http://{host}:{port}{APP_PATH}"
    profile_dir = browser_profile_dir()
    log_path = server_log_path()

    if is_server_healthy(host, port):
        _open_url_detached(url, app_mode=app_mode, profile_dir=profile_dir)
        return 0

    if not on_demand:
        unit_file = systemd_unit_path()
        if systemd_user_available() and unit_file.is_file():
            subprocess.run(
                ["systemctl", "--user", "start", SERVICE_NAME],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if not wait_for_server(host, port, timeout=wait_timeout):
                _spawn_server(host, port, detached=True, log_path=log_path)
                if not wait_for_server(host, port, timeout=wait_timeout):
                    print(f"error: no se pudo arrancar Huion Books en {url} (revisa {log_path})", file=sys.stderr)
                    return 1
        else:
            _spawn_server(host, port, detached=True, log_path=log_path)
            if not wait_for_server(host, port, timeout=wait_timeout):
                print(f"error: no se pudo arrancar Huion Books en {url} (revisa {log_path})", file=sys.stderr)
                return 1
        _open_url_detached(url, app_mode=app_mode, profile_dir=profile_dir)
        return 0

    # On-demand mode: keep server tied to the dedicated app window lifecycle.
    server_proc = _spawn_server(host, port, detached=False, log_path=log_path)
    if not wait_for_server(host, port, timeout=wait_timeout):
        _terminate_process(server_proc)
        print(f"error: no se pudo arrancar Huion Books en {url} (revisa {log_path})", file=sys.stderr)
        return 1

    def _handle_signal(_signum: int, _frame: object) -> None:
        _terminate_process(server_proc)
        raise SystemExit(0)

    prev_term = signal.signal(signal.SIGTERM, _handle_signal)
    try:
        browser_bin = find_app_browser() if app_mode else None
        if app_mode and browser_bin:
            profile_dir.mkdir(parents=True, exist_ok=True)
            cmd = build_browser_command(
                url,
                app_mode=True,
                profile_dir=profile_dir,
                browser_bin=browser_bin,
            )
            subprocess.run(cmd, stdin=subprocess.DEVNULL, check=False)
        else:
            _open_url_detached(url, app_mode=False, profile_dir=profile_dir)
            server_proc.wait()
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, prev_term)
        _terminate_process(server_proc)
    return 0


def _refresh_desktop_caches(xdg_data_home: Path | None = None) -> None:
    data_home = _data_home(xdg_data_home)
    apps_dir = data_home / "applications"
    icons_dir = data_home / "icons" / "hicolor"
    if shutil.which("update-desktop-database") and apps_dir.is_dir():
        subprocess.run(
            ["update-desktop-database", str(apps_dir)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    if shutil.which("gtk-update-icon-cache") and (icons_dir / "index.theme").is_file():
        subprocess.run(
            ["gtk-update-icon-cache", "-f", "-t", str(icons_dir)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def install_desktop(
    *,
    on_demand: bool = False,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    start_service: bool = True,
    xdg_data_home: Path | None = None,
    xdg_config_home: Path | None = None,
    exec_cmd: str | None = None,
    run_systemctl: bool = True,
) -> dict:
    mode: Literal["service", "on-demand"] = "on-demand" if on_demand else "service"
    cmd = exec_cmd or resolve_executable()

    icon_path = icon_dest_path(xdg_data_home)
    icon_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ICON_SOURCE, icon_path)
    os.chmod(icon_path, 0o644)

    desktop_path = desktop_entry_path(xdg_data_home)
    desktop_path.parent.mkdir(parents=True, exist_ok=True)
    desktop_path.write_text(
        render_desktop_entry(
            cmd,
            mode=mode,
            host=host,
            port=port,
            icon=str(icon_path),
            wm_class=chromium_app_wm_class(host, port),
        ),
        encoding="utf-8",
    )
    os.chmod(desktop_path, 0o644)

    unit_path = systemd_unit_path(xdg_config_home)
    service_active = False
    service_file_out: str | None = None

    if mode == "service":
        unit_path.parent.mkdir(parents=True, exist_ok=True)
        unit_path.write_text(
            render_systemd_unit(cmd, host=host, port=port),
            encoding="utf-8",
        )
        os.chmod(unit_path, 0o644)
        service_file_out = str(unit_path)
        if run_systemctl and systemd_user_available():
            subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
            if start_service:
                subprocess.run(["systemctl", "--user", "enable", SERVICE_NAME], check=False)
                res = subprocess.run(["systemctl", "--user", "restart", SERVICE_NAME], check=False)
                service_active = res.returncode == 0
    else:
        if run_systemctl and systemd_user_available():
            subprocess.run(
                ["systemctl", "--user", "disable", "--now", SERVICE_NAME],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        if unit_path.exists():
            unit_path.unlink()
            if run_systemctl and systemd_user_available():
                subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)

    _refresh_desktop_caches(xdg_data_home)
    return {
        "mode": mode,
        "desktop_file": str(desktop_path),
        "icon_file": str(icon_path),
        "service_file": service_file_out,
        "service_active": service_active,
        "browser": find_app_browser(),
        "exec_cmd": cmd,
    }


def uninstall_desktop(
    *,
    xdg_data_home: Path | None = None,
    xdg_config_home: Path | None = None,
    run_systemctl: bool = True,
) -> dict:
    removed: list[str] = []
    unit_path = systemd_unit_path(xdg_config_home)
    if run_systemctl and systemd_user_available():
        subprocess.run(
            ["systemctl", "--user", "disable", "--now", SERVICE_NAME],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    if unit_path.exists():
        unit_path.unlink()
        removed.append(str(unit_path))
        if run_systemctl and systemd_user_available():
            subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)

    for path in (desktop_entry_path(xdg_data_home), icon_dest_path(xdg_data_home)):
        if path.exists():
            path.unlink()
            removed.append(str(path))

    _refresh_desktop_caches(xdg_data_home)
    return {"removed": removed}
