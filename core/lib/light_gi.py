"""Import this before gi.repository in a program that runs GLib's main loop and never awaits GLib from asyncio.

PyGObject loads asyncio, with logging and OpenSSL behind it, only to offer an event loop BrOS does not use. That is
more than half the work of starting a small GLib program, and memory for as long as it stays open. Real asyncio still
imports afterwards. If a new PyGObject needs more of it, programs load the ordinary way.
"""
import sys
from types import ModuleType

if not {"asyncio", "gi"} & sys.modules.keys():
    # What PyGObject asks for while it loads. None is its own answer when no asyncio loop is running.
    stand_in = ModuleType("asyncio")
    stand_in.InvalidStateError = type("InvalidStateError", (Exception,), {})
    stand_in._get_running_loop = lambda: None
    sys.modules["asyncio"] = stand_in
    try:
        import gi._ossighelper as signals
        dummy = signals.DummyEventLoop
        signals.get_event_loop = lambda _context: dummy
        from gi.repository import Gio  # noqa: F401
    except (ImportError, AttributeError):
        for name in [name for name in sys.modules if name.partition(".")[0] == "gi"]:
            del sys.modules[name]
    finally:
        del sys.modules["asyncio"]
