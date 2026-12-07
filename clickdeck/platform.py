"""Linux 桌面和用户服务适配。"""
import os
import re
import subprocess
from pathlib import Path

import dbus

UNIT = "clickdeck.service"
NAME = "io.github.ClickDeck.Bridge"
PATH = "/io/github/ClickDeck/Bridge"
ATV_PATH = "/org/atvvoice/Daemon"
ATV = "org.atvvoice.Daemon"


def run(*args, check=True, timeout=4):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or f"{args[0]} 执行失败")
    return result.stdout.strip()


def unit(action, name, check=True):
    return run("systemctl", "--user", action, name, check=check)


def optional(*args):
    try:
        return run(*args)
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return ""


def current_engine(bus):
    return optional("fcitx5-remote", "-n") if bus.name_has_owner("org.fcitx.Fcitx5") else ""


def devices():
    bus = dbus.SystemBus()
    if not bus.name_has_owner("org.bluez"):
        raise OSError("蓝牙服务不可用")
    objects = dbus.Interface(bus.get_object("org.bluez", "/"),
                             "org.freedesktop.DBus.ObjectManager").GetManagedObjects()
    return {str(d["Address"]).upper(): {"name": str(d.get("Alias", d["Address"])),
            "connected": bool(d.get("Connected")), "resolved": bool(d.get("ServicesResolved")),
            "adapter": str(d.get("Adapter", "")),
            "battery": int(obj.get("org.bluez.Battery1", {}).get("Percentage", -1))}
            for obj in objects.values() if (d := obj.get("org.bluez.Device1")) and d.get("Paired")
            and "chromecast" in (str(d.get("Name", "")) + str(d.get("Alias", ""))).lower()}


def audio(bus):
    result = {}
    for name in bus.list_names():
        if not name.startswith("org.atvvoice."):
            continue
        try:
            props = dbus.Interface(bus.get_object(name, ATV_PATH), dbus.PROPERTIES_IFACE).GetAll(ATV)
            pid = bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus").GetConnectionUnixProcessID(name, dbus_interface="org.freedesktop.DBus")
            args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            result[str(name)] = dict(pid=int(pid), address=str(props["DeviceAddress"]).upper(),
                                     source=str(props["NodeName"]), state=str(props["State"]),
                                     hold=b"--mic-on-demand" not in args and
                                     Path(os.fsdecode(args[0])).name in {"atvvoice", "clickdeck-audio"})
        except (dbus.DBusException, OSError, KeyError):
            continue
    return result


class Keyboard:
    def __init__(self):
        self.x = None
        self.physical_ids = []

    def prepare(self, keys):
        from Xlib import X, XK, display
        if os.environ.get("XDG_SESSION_TYPE") != "x11":
            raise RuntimeError("按住听写需要 X11 会话")
        if not self.x:
            self.x = display.Display()
        if not self.x.has_extension("XTEST"):
            raise RuntimeError("X11 缺少 XTEST 扩展")
        XK.load_keysym_group("xf86")
        from .keycodes import x11_code
        def resolve(key):
            return self.x.keysym_to_keycode(XK.string_to_keysym(key.replace("XF86", "XF86_", 1)))
        codes = [x11_code(key, resolve) for key in keys]
        if not all(codes) or len(set(codes)) != len(codes):
            raise ValueError("当前键盘布局无法输出这个组合")
        down = self.x.query_keymap()
        mask = self.x.screen().root.query_pointer().mask
        if mask & (X.ShiftMask | X.ControlMask | X.Mod1Mask | X.Mod4Mask) or any(
            down[c // 8] & (1 << (c % 8)) for c in codes
        ):
            raise RuntimeError("实体键盘正按住组合键，本次已跳过")
        self.refresh_devices()
        return codes

    def refresh_devices(self):
        listing = run("xinput", "list", "--short")
        self.physical_ids = [m[1] for line in listing.splitlines()
                             if "XTEST" not in line and (m := re.search(r"id=(\d+)\s+\[slave\s+keyboard", line))]

    def physical(self, code):
        # 只比较待释放键的瞬时状态，不保留任何键盘输入。
        self.refresh_devices()
        return any(f"key[{code}]=down" in run("xinput", "query-state", device)
                   for device in self.physical_ids)

    def emit(self, kind, code):
        from Xlib.ext import xtest
        xtest.fake_input(self.x, kind, code)
        self.x.sync()

    def press(self, code):
        from Xlib import X
        self.emit(X.KeyPress, code)

    def release(self, code):
        from Xlib import X
        self.emit(X.KeyRelease, code)
