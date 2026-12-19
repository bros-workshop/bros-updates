"""Keep the logind inhibitor fd only for the active copy, including verification and publication."""
from contextlib import contextmanager
import ctypes
import os


@contextmanager
def hold(reason):
    # logind closes the inhibitor automatically on crash. No watchdog or waiting helper.
    systemd = ctypes.CDLL("libsystemd.so.0")
    bus, reply = ctypes.c_void_p(), ctypes.c_void_p()
    fd = ctypes.c_int(-1)
    try:
        if systemd.sd_bus_open_system(ctypes.byref(bus)) < 0:
            raise OSError("logind")
        status = systemd.sd_bus_call_method(
            bus, b"org.freedesktop.login1", b"/org/freedesktop/login1",
            b"org.freedesktop.login1.Manager", b"Inhibit", None, ctypes.byref(reply),
            b"ssss", b"sleep:shutdown", b"Big Bro", reason.encode(), b"block")
        if status < 0 or systemd.sd_bus_message_read(reply, b"h", ctypes.byref(fd)) != 1:
            raise OSError("inhibit")
        token = os.dup(fd.value)
    finally:
        systemd.sd_bus_message_unref(reply)
        systemd.sd_bus_unref(bus)
    try:
        yield
    finally:
        os.close(token)
