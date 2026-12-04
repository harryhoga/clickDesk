"""向桌面面板发布咔嗒入口和静态右键菜单。"""
import subprocess
import sys
from pathlib import Path

import dbus
import dbus.service

IFACE = "org.kde.StatusNotifierItem"
WATCHER = "org.kde.StatusNotifierWatcher"
MENU_IFACE = "com.canonical.dbusmenu"
MENU_PATH = "/Menu"
SETTINGS = "io.github.ClickDeck.Settings"


class TrayMenu(dbus.service.Object):
    def __init__(self, bus, open_settings, quit_app):
        super().__init__(bus, MENU_PATH)
        self.actions = {1: open_settings, 2: quit_app}
        self.items = {0: {"children-display": "submenu"},
                      1: {"label": "打开设置"}, 2: {"label": "退出咔嗒"}}

    def properties(self, item, names):
        if item not in self.items:
            raise dbus.exceptions.DBusException("菜单项不存在", name=MENU_IFACE + ".InvalidMenuitem")
        return dbus.Dictionary({k: v for k, v in self.items[item].items() if not names or k in names},
                               signature="sv")

    @dbus.service.method(MENU_IFACE, in_signature="iias", out_signature="u(ia{sv}av)")
    def GetLayout(self, parent, depth, names):
        children = dbus.Array(signature="v")
        if parent == 0 and depth != 0:
            for item in self.actions:
                node = (item, self.properties(item, names), dbus.Array(signature="v"))
                children.append(dbus.Struct(node, signature="ia{sv}av", variant_level=1))
        return 1, (parent, self.properties(parent, names), children)

    @dbus.service.method(MENU_IFACE, in_signature="aias", out_signature="a(ia{sv})")
    def GetGroupProperties(self, ids, names):
        return [(i, self.properties(i, names)) for i in (ids or self.items) if i in self.items]

    @dbus.service.method(MENU_IFACE, in_signature="is", out_signature="v")
    def GetProperty(self, item, name):
        props = self.properties(item, [])
        if name not in props:
            raise dbus.exceptions.DBusException("菜单项属性不存在", name=MENU_IFACE + ".InvalidProperty")
        return props[name]

    @dbus.service.method(MENU_IFACE, in_signature="isvu", out_signature="")
    def Event(self, item, event, data, timestamp):
        if item not in self.items:
            raise dbus.exceptions.DBusException("菜单项不存在", name=MENU_IFACE + ".InvalidMenuitem")
        if event == "clicked" and item in self.actions:
            self.actions[item]()

    @dbus.service.method(MENU_IFACE, in_signature="a(isvu)", out_signature="ai")
    def EventGroup(self, events):
        errors = []
        for item, event, data, timestamp in events:
            if item in self.items:
                self.Event(item, event, data, timestamp)
            else:
                errors.append(item)
        return errors

    @dbus.service.method(MENU_IFACE, in_signature="i", out_signature="b")
    def AboutToShow(self, item):
        return False

    @dbus.service.method(MENU_IFACE, in_signature="ai", out_signature="aiai")
    def AboutToShowGroup(self, ids):
        return [], [i for i in ids if i not in self.items]

    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != MENU_IFACE:
            return {}
        return dict(Version=dbus.UInt32(3), TextDirection="ltr", Status="normal",
                    IconThemePath=dbus.Array(signature="s"))

    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="ss", out_signature="v")
    def Get(self, interface, name):
        return self.GetAll(interface)[name]


class Tray(dbus.service.Object):
    def __init__(self, bus, quit_app):
        super().__init__(bus, "/StatusNotifierItem")
        self.bus = bus
        self.quit_app = quit_app
        self.closing = False
        self.launched = None
        self.menu = TrayMenu(bus, self.open_settings, self.quit)
        self.watch = bus.watch_name_owner(WATCHER, self.register)

    def register(self, owner):
        if owner:
            obj = self.bus.get_object(WATCHER, "/StatusNotifierWatcher", introspect=False)
            obj.RegisterStatusNotifierItem("/StatusNotifierItem", dbus_interface=WATCHER,
                                           reply_handler=lambda: None, error_handler=lambda exc: None)

    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != IFACE:
            return {}
        return dict(Category="Hardware", Id="clickdeck", Title="咔嗒", Status="Active",
                    IconName="io.github.ClickDeck", ItemIsMenu=dbus.Boolean(False),
                    Menu=dbus.ObjectPath(MENU_PATH))

    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="ss", out_signature="v")
    def Get(self, interface, name):
        return self.GetAll(interface)[name]

    def settings_window(self):
        try:
            owner = self.bus.get_name_owner(SETTINGS)
        except dbus.DBusException as exc:
            if exc.get_dbus_name() == "org.freedesktop.DBus.Error.NameHasNoOwner":
                return None
            raise
        return self.bus.get_object(owner, "/Settings", introspect=False)

    def open_settings(self):
        if self.closing:
            return
        window = self.settings_window()
        if window:
            window.Present(reply_handler=lambda: None, error_handler=lambda exc: None)
            return
        if self.launched and self.launched.poll() is None:
            return
        launcher = Path("/usr/bin/clickdeck")
        if sys.prefix != sys.base_prefix or not launcher.exists():
            command = [sys.executable, "-m", "clickdeck"]
        else:
            command = [launcher]
        self.launched = subprocess.Popen(command, start_new_session=True)

    def quit(self):
        if self.closing:
            return
        self.closing = True
        window = self.settings_window()
        if window:
            # 先结束窗口的状态轮询，避免服务退出后又被 D-Bus 激活。
            window.Quit(reply_handler=self.quit_app, error_handler=lambda exc: self.quit_app(), timeout=3)
            return
        if self.launched and self.launched.poll() is None:
            self.launched.terminate()
        self.quit_app()

    @dbus.service.method(IFACE, in_signature="ii", out_signature="")
    def Activate(self, x, y):
        self.open_settings()
