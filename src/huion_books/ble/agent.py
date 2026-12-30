"""Temporary `bluetoothctl` NoInputNoOutput agent helper for unbonded X10 pairing."""
from __future__ import annotations

import logging
import os
import pty
import select
import shutil
import signal
import threading
import time
from contextlib import contextmanager
from typing import Iterator

log = logging.getLogger("huion_books.ble.agent")


@contextmanager
def temporary_bt_agent() -> Iterator[None]:
    """Run a temporary `bluetoothctl` NoInputNoOutput agent responding `yes` to pairing prompts."""
    if not shutil.which("bluetoothctl"):
        log.warning("bluetoothctl not found; relying on desktop Bluetooth agent")
        yield
        return

    stop_event = threading.Event()
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("bluetoothctl", ["bluetoothctl"])

    def _loop() -> None:
        buf = b""
        try:
            os.write(fd, b"agent NoInputNoOutput\ndefault-agent\n")
        except OSError:
            return
        while not stop_event.is_set():
            try:
                ready, _, _ = select.select([fd], [], [], 0.2)
            except (OSError, ValueError):
                break
            if not ready:
                continue
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            for prompt in (b"Accept pairing (yes/no):", b"Confirm passkey", b"Authorize service"):
                if prompt in buf:
                    try:
                        os.write(fd, b"yes\n")
                        log.debug("accepted Bluetooth pairing prompt")
                    except OSError:
                        return
                    buf = b""
                    break
            if len(buf) > 8192:
                buf = buf[-2048:]

    thread = threading.Thread(target=_loop, daemon=True)
    thread.start()
    time.sleep(0.35)
    try:
        yield
    finally:
        stop_event.set()
        try:
            os.write(fd, b"quit\n")
        except OSError:
            pass
        time.sleep(0.15)
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
