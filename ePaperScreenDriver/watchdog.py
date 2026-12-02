"""Tells systemd the service is ready and still alive (sd_notify, without extra packages).

With WatchdogSec in the unit, systemd restarts the service when the "alive" messages
stop, e.g. when the panel's busy pin never clears and the driver waits forever.
"""
import os
import socket


def notify(message: str, address: str = None) -> bool:
    """Send e.g. "READY=1" or "WATCHDOG=1"; False when not run by systemd."""
    address = address or os.environ.get("NOTIFY_SOCKET")
    if not address:
        return False
    if address.startswith("@"):  # abstract socket
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.sendto(message.encode(), address)
    return True
