"""Exceptions for the Huion Note X10 BLE offline protocol."""
from __future__ import annotations


class TransportClosed(Exception):
    """The BLE transport closed (device disconnected / EOF)."""


class PinRequired(Exception):
    """Device requested a 6-digit PIN but none was supplied."""


class AuthFailed(Exception):
    """The device rejected the auth handshake."""
