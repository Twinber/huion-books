"""Raw-fd BlueZ D-Bus transport for the Huion Note X10 on Ubuntu/BlueZ 5.85."""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
from typing import Callable, Optional

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from huion_books.ble.errors import TransportClosed
from huion_books.ble.frames import heart_beat

BLUEZ = "org.bluez"
ADAPTER_PATH = "/org/bluez/hci0"

log = logging.getLogger("huion_books.ble.transport")


def find_tablet_mac() -> str | None:
    """Find a known Huion Note X10 (VID 0x256C, PID 0x8251) in BlueZ."""
    try:
        out = subprocess.check_output(
            ["busctl", "tree", "--list", BLUEZ], text=True, stderr=subprocess.DEVNULL
        )
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return None
    for line in out.splitlines():
        path = line.strip()
        if "/dev_" not in path or "/" in path.split("/dev_")[-1]:
            continue
        try:
            modalias = subprocess.check_output(
                ["busctl", "get-property", BLUEZ, path, "org.bluez.Device1", "Modalias"],
                text=True, stderr=subprocess.DEVNULL,
            )
            if "256C" in modalias.upper() and "8251" in modalias:
                return path.split("/dev_")[-1].replace("_", ":")
        except (subprocess.CalledProcessError, OSError):
            continue
    return None


async def get_tablet_status(mac: str = "") -> dict:
    """Read cached BlueZ connection and battery state without sending GATT traffic."""
    target_mac = mac.strip() or find_tablet_mac() or ""
    empty = {
        "connected": False,
        "mac": target_mac,
        "name": None,
        "battery": None,
        "services_resolved": False,
    }
    if not target_mac:
        return empty

    device_path = f"{ADAPTER_PATH}/dev_{target_mac.replace(':', '_')}"
    bus: Optional[MessageBus] = None
    try:
        bus = await asyncio.wait_for(MessageBus(bus_type=BusType.SYSTEM).connect(), timeout=2.0)

        async def _prop(iface: str, prop: str):
            assert bus is not None
            reply = await asyncio.wait_for(
                bus.call(
                    Message(
                        destination=BLUEZ,
                        path=device_path,
                        interface="org.freedesktop.DBus.Properties",
                        member="Get",
                        signature="ss",
                        body=[iface, prop],
                    )
                ),
                timeout=1.5,
            )
            if reply.message_type == MessageType.ERROR or not reply.body:
                return None
            return reply.body[0].value

        connected = (await _prop("org.bluez.Device1", "Connected")) is True
        services_resolved = (await _prop("org.bluez.Device1", "ServicesResolved")) is True
        name = await _prop("org.bluez.Device1", "Alias") or await _prop("org.bluez.Device1", "Name")
        battery_raw = await _prop("org.bluez.Battery1", "Percentage")
        battery = int(battery_raw) if isinstance(battery_raw, (int, float)) else None
        return {
            "connected": connected,
            "mac": target_mac,
            "name": name,
            "battery": battery,
            "services_resolved": services_resolved,
        }
    except Exception as exc:
        log.debug("get_tablet_status failed for %s: %s", target_mac, exc)
        return empty
    finally:
        if bus is not None:
            bus.disconnect()


class BleTransport:
    def __init__(self, mac: str, keepalive: float = 5.0, force_fresh_connect: bool = True):
        self.mac = mac
        self.device_path = f"{ADAPTER_PATH}/dev_{mac.replace(':', '_')}"
        self.ffe1_path = f"{self.device_path}/service0025/char0026"
        self.ffe2_path = f"{self.device_path}/service0025/char002a"
        self.bus: Optional[MessageBus] = None
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._closed = False
        self._keepalive = keepalive
        self._force_fresh = force_fresh_connect
        self._ka_task: Optional[asyncio.Task] = None
        self._notify_fd: Optional[int] = None
        self._write_fd: Optional[int] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._on_signal_cb: Optional[Callable[[bytes], None]] = None

    async def _get_prop(self, path: str, iface: str, prop: str):
        assert self.bus is not None
        reply = await self.bus.call(Message(
            destination=BLUEZ, path=path,
            interface="org.freedesktop.DBus.Properties", member="Get",
            signature="ss", body=[iface, prop],
        ))
        if reply.message_type == MessageType.ERROR:
            return None
        return reply.body[0].value if reply.body else None

    async def connect(self) -> None:
        self.bus = await MessageBus(bus_type=BusType.SYSTEM, negotiate_unix_fd=True).connect()
        if self._force_fresh and await self._get_prop(self.device_path, "org.bluez.Device1", "Connected") is True:
            log.info("disconnecting previous link to %s for clean GATT state", self.mac)
            await self.bus.call(Message(
                destination=BLUEZ, path=self.device_path,
                interface="org.bluez.Device1", member="Disconnect",
            ))
            for _ in range(25):
                if await self._get_prop(self.device_path, "org.bluez.Device1", "Connected") is False:
                    break
                await asyncio.sleep(0.2)

        self.bus.add_message_handler(self._on_dbus_signal)
        await self.bus.call(Message(
            destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus", member="AddMatch", signature="s",
            body=[
                f"type='signal',sender='{BLUEZ}',"
                f"interface='org.freedesktop.DBus.Properties',"
                f"member='PropertiesChanged',"
                f"path_namespace='{self.device_path}'"
            ],
        ))

        reply = await self.bus.call(Message(
            destination=BLUEZ, path=self.device_path,
            interface="org.bluez.Device1", member="Connect",
        ))
        if reply.message_type == MessageType.ERROR and "AlreadyConnected" not in (reply.error_name or ""):
            if await self._get_prop(self.device_path, "org.bluez.Device1", "Connected") is not True:
                raise TransportClosed(
                    f"BLE connect to {self.mac} failed: {reply.error_name} {reply.body}. "
                    "Comprueba que la X10 esté despierta, desconectada del móvil y con BlueZ parcheado."
                )

        resolved = False
        for _ in range(80):
            c = await self._get_prop(self.device_path, "org.bluez.Device1", "Connected")
            sr = await self._get_prop(self.device_path, "org.bluez.Device1", "ServicesResolved")
            if c is True and sr is True:
                resolved = True
                break
            await asyncio.sleep(0.1)
        if not resolved:
            raise TransportClosed(
                f"GATT services not resolved for {self.mac}. Comprueba el agente BT y que la X10 esté cerca."
            )

        # Acquire raw fds for reliable Ubuntu/BlueZ 5.85 communication
        rn = await self.bus.call(Message(
            destination=BLUEZ, path=self.ffe1_path,
            interface="org.bluez.GattCharacteristic1", member="AcquireNotify",
            signature="a{sv}", body=[{}],
        ))
        if rn.message_type != MessageType.ERROR:
            idx = rn.body[0]
            self._notify_fd = rn.unix_fds[idx] if rn.unix_fds else idx
            self._loop = asyncio.get_running_loop()
            self._loop.add_reader(self._notify_fd, self._on_notify_fd)
            log.info("AcquireNotify FFE1 OK (fd=%d, MTU=%s)", self._notify_fd, rn.body[1])
        else:
            log.warning("AcquireNotify FFE1 failed (%s); falling back to StartNotify", rn.error_name)
            await self._start_notify(self.ffe1_path)

        await self._start_notify(self.ffe2_path)

        rw = await self.bus.call(Message(
            destination=BLUEZ, path=self.ffe2_path,
            interface="org.bluez.GattCharacteristic1", member="AcquireWrite",
            signature="a{sv}", body=[{}],
        ))
        if rw.message_type != MessageType.ERROR:
            idx = rw.body[0]
            self._write_fd = rw.unix_fds[idx] if rw.unix_fds else idx
            log.info("AcquireWrite FFE2 OK (fd=%d, MTU=%s)", self._write_fd, rw.body[1])
        else:
            log.warning("AcquireWrite FFE2 failed (%s); will use D-Bus WriteValue", rw.error_name)

        self._ka_task = asyncio.create_task(self._keepalive_loop())

    async def _start_notify(self, path: str) -> None:
        assert self.bus is not None
        reply = await self.bus.call(Message(
            destination=BLUEZ, path=path,
            interface="org.bluez.GattCharacteristic1", member="StartNotify",
        ))
        if reply.message_type == MessageType.ERROR and "InProgress" not in (reply.error_name or ""):
            raise TransportClosed(f"StartNotify {path} failed: {reply.error_name} {reply.body}")

    def _on_dbus_signal(self, msg: Message) -> bool:
        if msg.message_type != MessageType.SIGNAL or msg.member != "PropertiesChanged":
            return False
        if not msg.body or len(msg.body) < 2 or not isinstance(msg.body[1], dict):
            return False
        changed = msg.body[1]
        if "Value" in changed and isinstance(msg.path, str) and msg.path in (self.ffe1_path, self.ffe2_path):
            self._queue.put_nowait(bytes(changed["Value"].value))
        elif msg.path == self.device_path and "Connected" in changed and not changed["Connected"].value:
            self._closed = True
            self._queue.put_nowait(None)
        return False

    def _on_notify_fd(self) -> None:
        if self._notify_fd is None:
            return
        try:
            data = os.read(self._notify_fd, 512)
        except OSError:
            self._detach_notify_fd()
            if not self._closed:
                self._closed = True
                self._queue.put_nowait(None)
            return
        if not data:
            self._detach_notify_fd()
            if not self._closed:
                self._closed = True
                self._queue.put_nowait(None)
            return
        self._queue.put_nowait(data)

    def _detach_notify_fd(self) -> None:
        if self._notify_fd is not None:
            if self._loop is not None:
                try:
                    self._loop.remove_reader(self._notify_fd)
                except Exception:
                    pass
            try:
                os.close(self._notify_fd)
            except OSError:
                pass
            self._notify_fd = None

    async def send(self, frame: bytes) -> None:
        if self._write_fd is not None:
            try:
                os.write(self._write_fd, frame)
                return
            except OSError as exc:
                raise TransportClosed(f"fd write failed: {exc}") from exc
        assert self.bus is not None
        reply = await self.bus.call(Message(
            destination=BLUEZ, path=self.ffe2_path,
            interface="org.bluez.GattCharacteristic1", member="WriteValue",
            signature="aya{sv}", body=[bytearray(frame), {"type": Variant("s", "command")}],
        ))
        if reply.message_type == MessageType.ERROR:
            raise TransportClosed(f"WriteValue failed: {reply.error_name} {reply.body}")

    async def recv(self, timeout: Optional[float] = None) -> bytes:
        item = await asyncio.wait_for(self._queue.get(), timeout=timeout)
        if item is None:
            raise TransportClosed("device disconnected")
        return item

    async def _keepalive_loop(self) -> None:
        try:
            while not self._closed:
                await asyncio.sleep(self._keepalive)
                if not self._closed:
                    await self.send(heart_beat())
        except (asyncio.CancelledError, TransportClosed):
            pass

    async def close(self) -> None:
        self._closed = True
        if self._ka_task:
            self._ka_task.cancel()
        self._detach_notify_fd()
        if self._write_fd is not None:
            try:
                os.close(self._write_fd)
            except OSError:
                pass
            self._write_fd = None
        if self.bus:
            self.bus.disconnect()
            self.bus = None
