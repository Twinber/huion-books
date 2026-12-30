from pathlib import Path

from huion_books.cli import build_parser
from huion_books.desktop import (
    build_browser_command,
    chromium_app_wm_class,
    desktop_entry_path,
    icon_dest_path,
    install_desktop,
    render_desktop_entry,
    render_systemd_unit,
    systemd_unit_path,
    uninstall_desktop,
)


def test_chromium_app_wm_class():
    assert chromium_app_wm_class("127.0.0.1", 8765) == "chrome-127.0.0.1__huion-books-Default"


def test_render_desktop_entry_service_and_on_demand():
    svc = render_desktop_entry("/usr/local/bin/huion-books", mode="service", host="127.0.0.1", port=8765)
    assert "Exec=/usr/local/bin/huion-books launch --host 127.0.0.1 --port 8765" in svc
    assert "StartupWMClass=chrome-127.0.0.1__huion-books-Default" in svc
    assert "Terminal=false" in svc
    assert "Actions=OpenBrowser;RestartService;" in svc
    assert "[Desktop Action OpenBrowser]" in svc
    assert "[Desktop Action RestartService]" in svc

    od = render_desktop_entry("/usr/local/bin/huion-books", mode="on-demand", host="127.0.0.1", port=9000)
    assert "Exec=/usr/local/bin/huion-books launch --on-demand --host 127.0.0.1 --port 9000" in od
    assert "Actions=OpenBrowser;" in od
    assert "[Desktop Action RestartService]" not in od


def test_render_systemd_unit():
    unit = render_systemd_unit("/opt/bin/huion-books", host="127.0.0.1", port=8765)
    assert "ExecStart=/opt/bin/huion-books serve --host 127.0.0.1 --port 8765" in unit
    assert "Restart=on-failure" in unit
    assert "Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin" in unit
    assert "WantedBy=default.target" in unit


def test_build_browser_command_app_and_fallback(tmp_path: Path, monkeypatch):
    profile = tmp_path / "profile"
    cmd = build_browser_command(
        "http://127.0.0.1:8765",
        app_mode=True,
        profile_dir=profile,
        browser_bin="/usr/bin/google-chrome",
    )
    assert cmd[0] == "/usr/bin/google-chrome"
    assert "--app=http://127.0.0.1:8765" in cmd
    assert f"--user-data-dir={profile}" in cmd
    assert "--class=huion-books" in cmd
    assert "--no-first-run" in cmd
    assert "--no-default-browser-check" in cmd
    assert "--disable-sync" in cmd

    monkeypatch.setattr("huion_books.desktop.shutil.which", lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else None)
    fallback = build_browser_command("http://127.0.0.1:8765", app_mode=True, profile_dir=profile)
    assert fallback == ["/usr/bin/xdg-open", "http://127.0.0.1:8765"]

    browser_mode = build_browser_command("http://127.0.0.1:8765", app_mode=False, profile_dir=profile)
    assert browser_mode == ["/usr/bin/xdg-open", "http://127.0.0.1:8765"]


def test_install_switch_and_uninstall_desktop(tmp_path: Path):
    data_home = tmp_path / "data"
    config_home = tmp_path / "config"
    user_cfg = config_home / "huion-books" / "config.json"
    user_cfg.parent.mkdir(parents=True, exist_ok=True)
    user_cfg.write_text('{"obsidian_root": "/tmp/vault"}\n', encoding="utf-8")

    # Install service mode
    res_svc = install_desktop(
        on_demand=False,
        xdg_data_home=data_home,
        xdg_config_home=config_home,
        exec_cmd="/opt/bin/huion-books",
        run_systemctl=False,
    )
    assert res_svc["mode"] == "service"
    assert desktop_entry_path(data_home).is_file()
    assert icon_dest_path(data_home).is_file()
    assert systemd_unit_path(config_home).is_file()
    entry_text = desktop_entry_path(data_home).read_text(encoding="utf-8")
    assert "RestartService" in entry_text
    assert f"Icon={icon_dest_path(data_home)}" in entry_text
    assert "StartupWMClass=chrome-127.0.0.1__huion-books-Default" in entry_text
    assert not (data_home / "icons" / "hicolor" / "icon-theme.cache").exists()

    # Switch to on-demand removes stale systemd unit
    res_od = install_desktop(
        on_demand=True,
        xdg_data_home=data_home,
        xdg_config_home=config_home,
        exec_cmd="/opt/bin/huion-books",
        run_systemctl=False,
    )
    assert res_od["mode"] == "on-demand"
    assert res_od["service_file"] is None
    assert not systemd_unit_path(config_home).exists()
    assert "--on-demand" in desktop_entry_path(data_home).read_text(encoding="utf-8")

    # Uninstall removes desktop artifacts but preserves user config
    removed = uninstall_desktop(
        xdg_data_home=data_home,
        xdg_config_home=config_home,
        run_systemctl=False,
    )
    assert len(removed["removed"]) == 2
    assert not desktop_entry_path(data_home).exists()
    assert not icon_dest_path(data_home).exists()
    assert user_cfg.is_file()


def test_cli_parser_desktop_commands():
    parser = build_parser()
    a1 = parser.parse_args(["launch", "--on-demand", "--browser", "--port", "9001"])
    assert a1.cmd == "launch" and a1.on_demand is True and a1.browser is True and a1.port == 9001

    a2 = parser.parse_args(["install-desktop", "--on-demand", "--no-start"])
    assert a2.cmd == "install-desktop" and a2.on_demand is True and a2.no_start is True

    a3 = parser.parse_args(["uninstall-desktop"])
    assert a3.cmd == "uninstall-desktop"
