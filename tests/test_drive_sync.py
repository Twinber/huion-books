import shutil
import subprocess
from pathlib import Path

from huion_books.config import Settings
from huion_books.drive_sync import rclone_status, sync_to_drive


def test_rclone_missing_reports_gracefully(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    st = rclone_status(Settings(obsidian_root=str(tmp_path), rclone_remote="gdrive:HuionBooks"))
    assert st["installed"] is False
    assert st["ready"] is False
    res = sync_to_drive(Settings(obsidian_root=str(tmp_path), rclone_remote="gdrive:HuionBooks"))
    assert res["ok"] is False


def test_rclone_copy_invoked_when_ready(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/rclone")
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: "gdrive:\n")
    calls = []

    class Proc:
        returncode = 0
        stdout = "Transferred: 2 / 2"
        stderr = ""

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return Proc()

    monkeypatch.setattr(subprocess, "run", fake_run)
    res = sync_to_drive(Settings(obsidian_root=str(tmp_path), rclone_remote="gdrive:HuionBooks"))
    assert res["ok"] is True
    assert calls[0][:4] == ["rclone", "copy", str(tmp_path), "gdrive:HuionBooks"]
