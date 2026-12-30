"""Packet decoder for Huion Note X10 offline pages (0x87 / 0x88).

Adapted from Reginleif86/huion-note-x10-ble (MIT License).
"""
from __future__ import annotations

from dataclasses import dataclass

from huion_books.ble.frames import OrderCode

DEFAULT_MAX_X = 28200.0
DEFAULT_MAX_Y = 37400.0
DEFAULT_MAX_PRESS = 8191.0


@dataclass
class StylusPoint:
    x: int
    y: int
    press: int
    pen_down: bool


@dataclass
class Limits:
    max_x: float = DEFAULT_MAX_X
    max_y: float = DEFAULT_MAX_Y
    max_press: float = DEFAULT_MAX_PRESS


@dataclass
class Page:
    index: int
    max_x: float
    max_y: float
    max_press: float
    strokes: list[list[StylusPoint]]

    def to_dict(self) -> dict:
        return {
            "page": self.index,
            "max_x": self.max_x,
            "max_y": self.max_y,
            "max_press": self.max_press,
            "strokes": [
                [{"x": p.x, "y": p.y, "press": p.press, "pen_down": p.pen_down} for p in s]
                for s in self.strokes
            ],
        }


def decode_point(rec: bytes) -> StylusPoint:
    x = rec[0] | (rec[1] << 8)
    y = rec[2] | (rec[3] << 8)
    press = rec[4] | ((rec[5] & 0x1F) << 8)
    status = rec[5] >> 5
    return StylusPoint(x=x, y=y, press=press, pen_down=status != 0)


def decode_packet(pkt: bytes) -> list[StylusPoint]:
    n = (len(pkt) - 5) // 6
    return [decode_point(pkt[5 + k * 6 : 5 + k * 6 + 6]) for k in range(n)]


def packet_seq(pkt: bytes) -> int:
    return pkt[3] | (pkt[4] << 8)


def parse_max_data(pkt: bytes) -> Limits:
    if len(pkt) < 11 or pkt[1] != OrderCode.MAX_DATA:
        return Limits()
    return Limits(
        max_x=float(pkt[5] << 16 | pkt[4] << 8 | pkt[3]),
        max_y=float(pkt[8] << 16 | pkt[7] << 8 | pkt[6]),
        max_press=float(pkt[10] << 8 | pkt[9]),
    )


def points_to_strokes(points: list[StylusPoint]) -> list[list[StylusPoint]]:
    strokes: list[list[StylusPoint]] = []
    cur: list[StylusPoint] = []
    for p in points:
        if not p.pen_down or p.press == 0:
            if len(cur) > 1:
                strokes.append(cur)
            cur = []
        else:
            cur.append(p)
    if len(cur) > 1:
        strokes.append(cur)
    return strokes


def decode_page(packets: list[bytes], limits: Limits, index: int = 0) -> Page:
    pts = [p for pkt in packets for p in decode_packet(pkt)]
    return Page(
        index=index,
        max_x=limits.max_x,
        max_y=limits.max_y,
        max_press=limits.max_press,
        strokes=points_to_strokes(pts),
    )
