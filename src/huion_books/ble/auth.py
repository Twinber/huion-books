"""Local keyless auth for the Huion Note X10 offline BLE protocol.

Adapted from Reginleif86/huion-note-x10-ble (MIT License).
"""
from __future__ import annotations

from huion_books.ble.frames import OrderCode, build_command

_PWD_OFFSETS = (104, 117, 105, 111, 110, 35)  # ascii("huion#")


def verify_response(a: int, b: int, c: int) -> tuple[int, int, int]:
    return (
        ((a + b) << 2) % 255,
        ((b + c) << 2) % 255,
        ((c + 10) << 2) % 255,
    )


def build_verify_result(a: int, b: int, c: int) -> bytes:
    r1, r2, r3 = verify_response(a, b, c)
    return build_command(OrderCode.VERIFY_RESULT, r1, r2, r3, 0)


def encode_pwd(pin: str) -> list[int]:
    if len(pin) != 6 or not pin.isdigit():
        raise ValueError("PIN must be exactly 6 digits")
    return [ord(pin[i]) + _PWD_OFFSETS[i] for i in range(6)]


def build_verify_pwd_frames(pin: str) -> tuple[bytes, bytes]:
    e = encode_pwd(pin)
    return (
        build_command(OrderCode.VERIFY_PWD, 0x01, e[0], e[1], e[2]),
        build_command(OrderCode.VERIFY_PWD, 0x02, e[3], e[4], e[5]),
    )
