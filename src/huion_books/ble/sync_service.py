"""High-level BLE sync operations for the web API (non-destructive pull + explicit clear)."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from huion_books.ble.agent import temporary_bt_agent
from huion_books.ble.codec import Page
from huion_books.ble.session import DumpSession

log = logging.getLogger("huion_books.ble.sync")


@dataclass
class PullResult:
    mac: str
    pages: list[Page]
    incomplete_indices: list[int]
    page_count_hint: int


@dataclass
class ClearResult:
    mac: str
    requested: list[int]
    deleted: list[int]
    cache_cleared: bool


async def pull_pages_from_device(mac: str = "", pin: str = "") -> PullResult:
    """Connect over BLE and pull all stored pages WITHOUT deleting anything from the X10."""
    from huion_books.ble.transport import BleTransport, find_tablet_mac

    target_mac = mac.strip() or find_tablet_mac()
    if not target_mac:
        raise RuntimeError(
            "No se detectó la HUION Note X10 por Bluetooth. Verifica la MAC en Ajustes o despierta la tableta."
        )

    with temporary_bt_agent():
        transport = BleTransport(target_mac)
        try:
            session = DumpSession(transport, pin=pin or None)
            pages = await session.run()
            return PullResult(
                mac=target_mac,
                pages=pages,
                incomplete_indices=sorted(session.incomplete),
                page_count_hint=session.page_count_hint,
            )
        finally:
            await transport.close()


async def clear_pages_on_device(
    page_indices: list[int],
    mac: str = "",
    pin: str = "",
    clear_cache_after: bool = True,
) -> ClearResult:
    """Delete ONLY explicitly confirmed page indices from the X10."""
    from huion_books.ble.transport import BleTransport, find_tablet_mac

    target_mac = mac.strip() or find_tablet_mac()
    if not target_mac:
        raise RuntimeError("No se detectó la HUION Note X10 por Bluetooth.")

    unique_indices = sorted({int(i) for i in page_indices})
    if not unique_indices:
        return ClearResult(mac=target_mac, requested=[], deleted=[], cache_cleared=False)

    with temporary_bt_agent():
        transport = BleTransport(target_mac)
        try:
            session = DumpSession(transport, pin=pin or None)
            await session.open_and_handshake()
            deleted = await session.delete_pages(unique_indices)
            cache_ok = False
            if clear_cache_after and deleted:
                cache_ok = await session.clear_cache()
            return ClearResult(
                mac=target_mac,
                requested=unique_indices,
                deleted=deleted,
                cache_cleared=cache_ok,
            )
        finally:
            await transport.close()
