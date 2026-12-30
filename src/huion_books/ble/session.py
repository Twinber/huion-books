"""Multi-page dump session for Huion Note X10 (CURRENT_PAGE + optional auth).

Adapted from Reginleif86/huion-note-x10-ble and Twinber/huion-note-x10-ble (MIT).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional, Protocol

from huion_books.ble import auth, codec, frames
from huion_books.ble.errors import AuthFailed, PinRequired, TransportClosed
from huion_books.ble.frames import OrderCode

log = logging.getLogger("huion_books.ble.session")


class Transport(Protocol):
    async def connect(self) -> None: ...
    async def send(self, frame: bytes) -> None: ...
    async def recv(self, timeout: Optional[float] = None) -> bytes: ...
    async def close(self) -> None: ...


async def _recv_op(transport: Transport, op: int, timeout: float = 10.0) -> frames.HuionFrame:
    async def _await_op() -> frames.HuionFrame:
        while True:
            value = await transport.recv(timeout=timeout)
            fr = frames.parse_huion_frame(value)
            if fr and fr.op == op:
                return fr

    return await asyncio.wait_for(_await_op(), timeout=timeout * 3)


class DumpSession:
    def __init__(
        self,
        transport: Transport,
        pin: Optional[str] = None,
        idle_timeout: float = 5.0,
        max_pages: int = 64,
        auth_timeout: float = 3.0,
    ):
        self.t = transport
        self.pin = pin
        self.idle = idle_timeout
        self.max_pages = max_pages
        self.auth_timeout = min(idle_timeout, auth_timeout) if idle_timeout < auth_timeout else auth_timeout
        self.incomplete: set[int] = set()
        self.limits: codec.Limits = codec.Limits()
        self.page_count_hint: int = 0

    async def open_and_handshake(self) -> None:
        await self.t.connect()
        await self._authenticate()
        await self.t.send(frames.request_max_info())
        self.limits = codec.parse_max_data((await _recv_op(self.t, OrderCode.MAX_DATA)).raw)
        d1, d2 = frames.request_set_many_packet_distance()
        await self.t.send(d1)
        await self.t.send(d2)

    async def run(self) -> list[codec.Page]:
        await self.open_and_handshake()
        self.page_count_hint = await self._query_current_page()
        pages: list[codec.Page] = []
        if self.page_count_hint > 0:
            last_page = min(self.page_count_hint, self.max_pages - 1)
            for page in range(last_page + 1):
                count, packets = await self._fetch_page(page)
                if count == 0:
                    continue
                pages.append(codec.decode_page(packets, self.limits, index=page))
        else:
            for page in range(self.max_pages):
                count, packets = await self._fetch_page(page)
                if count == 0:
                    break
                pages.append(codec.decode_page(packets, self.limits, index=page))
        return pages

    async def _query_current_page(self) -> int:
        await self.t.send(frames.build_command(OrderCode.CURRENT_PAGE))
        try:
            resp = await _recv_op(self.t, OrderCode.CURRENT_PAGE, timeout=min(self.idle, 3.0))
        except (asyncio.TimeoutError, TransportClosed):
            return 0
        if len(resp.raw) >= 5:
            return resp.raw[3] | (resp.raw[4] << 8)
        return 0

    async def _authenticate(self) -> None:
        await self.t.send(frames.build_command(OrderCode.VERIFY_CONNECT))
        try:
            ch = await _recv_op(self.t, OrderCode.VERIFY_CONNECT, timeout=self.auth_timeout)
        except asyncio.TimeoutError:
            log.warning("no VERIFY_CONNECT challenge received; continuing without challenge")
            return
        a, b, c = ch.raw[3], ch.raw[4], ch.raw[5]
        await self.t.send(auth.build_verify_result(a, b, c))
        status = (await _recv_op(self.t, OrderCode.VERIFY_RESULT)).raw[3]
        if status == 2:
            if not self.pin:
                raise PinRequired("device requires a 6-digit PIN; configure tablet_pin in Settings")
            f1, f2 = auth.build_verify_pwd_frames(self.pin)
            await self.t.send(f1)
            await self.t.send(f2)
            status = (await _recv_op(self.t, OrderCode.VERIFY_RESULT)).raw[3]
        if status != 1:
            raise AuthFailed(f"auth rejected (status={status})")

    async def _fetch_page(self, page: int) -> tuple[int, list[bytes]]:
        await self.t.send(frames.request_page_data(page, 0))
        count = frames.parse_offline_count((await _recv_op(self.t, OrderCode.REQUEST_OFFLINE_DATA)).raw)
        if not count:
            return 0, []
        got: dict[int, bytes] = {}
        await self._drain_stream(got, count)
        await self._fill_gaps(page, got, count)
        missing = [s for s in range(1, count + 1) if s not in got]
        if missing:
            self.incomplete.add(page)
            log.warning("page %d incomplete: %d/%d packets; missing %s",
                        page, len(got), count, missing[:20])
        return count, [got[s] for s in sorted(got)]

    async def _drain_stream(self, got: dict[int, bytes], count: int) -> None:
        while True:
            try:
                value = await self.t.recv(timeout=self.idle)
            except (asyncio.TimeoutError, TransportClosed):
                return
            fr = frames.parse_huion_frame(value)
            if not fr or fr.op != OrderCode.RETURN_OFFLINE_DATA:
                continue
            seq = codec.packet_seq(fr.raw)
            if 1 <= seq <= count:
                got[seq] = fr.raw
                if seq == count:
                    return

    async def _fill_gaps(self, page: int, got: dict[int, bytes], count: int, max_rounds: int = 5) -> None:
        for _ in range(max_rounds):
            missing = [s for s in range(1, count + 1) if s not in got]
            if not missing:
                return
            for i in missing:
                await self.t.send(frames.build_get_page_package(page, i))
            while True:
                try:
                    value = await self.t.recv(timeout=self.idle)
                except (asyncio.TimeoutError, TransportClosed):
                    break
                fr = frames.parse_huion_frame(value)
                if fr and fr.op == OrderCode.GET_PAGE_PACKAGE and len(fr.raw) >= 6 and fr.raw[2] == 0x7E:
                    idx = codec.packet_seq(fr.raw)
                    if 1 <= idx <= count:
                        got[idx] = fr.raw
                        if all(s in got for s in range(1, count + 1)):
                            break

    async def delete_page(self, page: int) -> bool:
        await self.t.send(frames.build_delete_page(page))
        try:
            resp = await _recv_op(self.t, OrderCode.DELETE_PAGE)
        except (asyncio.TimeoutError, TransportClosed):
            return False
        return len(resp.raw) > 3 and resp.raw[3] == 1

    async def delete_pages(self, pages: list[int]) -> list[int]:
        deleted: list[int] = []
        for p in pages:
            if await self.delete_page(p):
                deleted.append(p)
            else:
                log.warning("device did not confirm delete of page %d", p)
        return deleted

    async def clear_cache(self) -> bool:
        await self.t.send(frames.build_clear_cache())
        try:
            resp = await _recv_op(self.t, OrderCode.CLEAR_CACHE)
        except (asyncio.TimeoutError, TransportClosed):
            return False
        return len(resp.raw) > 3 and resp.raw[3] == 1
