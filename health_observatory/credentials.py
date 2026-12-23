"""Local secrets. macOS Keychain writes never put the secret in subprocess arguments."""

import ctypes as ct
import getpass
import os
import sys
from pathlib import Path

NAMES = {
    "garmin": "GARMIN_API_KEY",
    "mcp_read": "HEALTH_MCP_READ_TOKEN",
    "mcp_write": "HEALTH_MCP_WRITE_TOKEN",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "compatible": "COMPATIBLE_API_KEY",
    "backup": "HEALTH_BACKUP_PASSPHRASE",
}
SERVICE = b"health-observatory"


def keychain(name, value=None):
    if sys.platform != "darwin":
        if value is None:
            return None
        raise ValueError("Use an environment variable on this operating system")
    security = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
    core = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    pointer = ct.c_void_p
    length = ct.c_uint32
    prefix = [pointer, length, ct.c_char_p, length, ct.c_char_p]
    security.SecKeychainFindGenericPassword.argtypes = [
        *prefix,
        ct.POINTER(length),
        ct.POINTER(pointer),
        ct.POINTER(pointer),
    ]
    security.SecKeychainAddGenericPassword.argtypes = [*prefix, length, ct.c_char_p, ct.POINTER(pointer)]
    security.SecKeychainItemModifyAttributesAndData.argtypes = [pointer, pointer, length, ct.c_char_p]
    security.SecKeychainItemFreeContent.argtypes = [pointer, pointer]
    core.CFRelease.argtypes = [pointer]
    core.CFRelease.restype = None
    account = name.encode()
    identifiers = (None, len(SERVICE), SERVICE, len(account), account)
    size, data, item = ct.c_uint32(), ct.c_void_p(), ct.c_void_p()
    status = security.SecKeychainFindGenericPassword(
        *identifiers, ct.byref(size), ct.byref(data), ct.byref(item)
    )
    try:
        if status not in (0, -25300):
            raise RuntimeError(f"Keychain unavailable (OSStatus {status})")
        if value is None:
            return ct.string_at(data, size.value).decode() if status == 0 else None
        encoded = value.encode()
        if status == 0:
            status = security.SecKeychainItemModifyAttributesAndData(item, None, len(encoded), encoded)
        else:
            status = security.SecKeychainAddGenericPassword(*identifiers, len(encoded), encoded, None)
        if status:
            raise RuntimeError(f"Keychain write failed (OSStatus {status})")
    finally:
        if data.value:
            security.SecKeychainItemFreeContent(None, data)
        if item.value:
            core.CFRelease(item)


def file_garmin_key(path):
    """Read either supported Garmin variable as literal text, without shell evaluation."""
    if not path.is_file():
        return None
    values = {}
    for line in path.read_text().splitlines():
        field, sep, raw = line.strip().removeprefix("export ").partition("=")
        if sep and field.strip() in ("GARMIN_API_KEY", "GARMIN_CONNECT_API_KEY"):
            value = raw.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            else:
                value = value.split(" #", 1)[0].strip()
            values[field.strip()] = value
    return values.get("GARMIN_API_KEY") or values.get("GARMIN_CONNECT_API_KEY")


def read(name):
    value = os.environ.get(NAMES.get(name, ""))
    if name == "garmin" and not value:
        value = os.environ.get("GARMIN_CONNECT_API_KEY") or file_garmin_key(
            Path(__file__).resolve().parents[1] / ".env"
        )
    return value or keychain(name)


def save(name, value):
    keychain(name, value)


def configure(name):
    if name not in NAMES or not sys.stdin.isatty():
        raise ValueError("Run credential setup in an interactive terminal")
    value = getpass.getpass("Enter credential (hidden): ").strip()
    if not value:
        raise ValueError("Empty credential")
    save(name, value)
    if name == "garmin":
        save("garmin_token", "{}")
