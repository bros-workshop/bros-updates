"""Private D-Bus fixture. Test-only UPower property and change signal."""
import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

DBusGMainLoop(set_as_default=True)
class Lid(dbus.service.Object):
    closed = False

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v")
    def Get(self, interface, key):
        return dbus.Boolean(self.closed)

    @dbus.service.signal("org.freedesktop.DBus.Properties", signature="sa{sv}as")
    def PropertiesChanged(self, interface, properties, invalidated):
        pass

    @dbus.service.method("test.Rain", in_signature="b")
    def Set(self, value):
        self.closed = bool(value)
        self.PropertiesChanged("org.freedesktop.UPower", {"LidIsClosed": dbus.Boolean(value)}, [])

name = dbus.service.BusName("org.freedesktop.UPower", bus=dbus.SessionBus())
fixture = Lid(name, "/org/freedesktop/UPower")
GLib.MainLoop().run()
