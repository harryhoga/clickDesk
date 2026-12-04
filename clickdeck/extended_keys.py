"""仅在映射录入框有焦点时，补充收取超出 X11 核心键码范围的键。"""
import ctypes
import fcntl
import struct
from pathlib import Path

from evdev import InputDevice, ecodes as E
from PySide6.QtCore import QSocketNotifier

from .keycodes import BY_CODE


def set_mask(fd, kind, codes):
    bits = bytearray(max(codes) // 8 + 1)
    for code in codes:
        bits[code // 8] |= 1 << (code % 8)
    buffer = ctypes.create_string_buffer(bytes(bits))
    # Linux EVIOCSMASK 只修改本次打开的 fd 的接收范围，不独占设备。
    fcntl.ioctl(fd, 0x40104593, struct.pack("=IIQ", kind, len(bits), ctypes.addressof(buffer)))


class ExtendedKeys:
    def __init__(self, window, remote_address, pressed):
        self.devices = {}
        for entry in Path("/sys/class/input").glob("event*"):
            if entry.resolve().is_relative_to("/sys/devices/virtual/input"):
                continue
            try:
                caps = (entry / "device/capabilities/key").read_text().split()
                # sysfs 以本机 unsigned long 为单位，从高位到低位显示位图。
                width = ctypes.sizeof(ctypes.c_ulong) * 8
                mask = sum(int(word, 16) << (i * width) for i, word in enumerate(reversed(caps)))
                high = [code for code in BY_CODE if code + 8 > 255 and mask & (1 << code)]
                if not high:
                    continue
                dev = InputDevice("/dev/input/" + entry.name)
            except OSError:
                continue
            try:
                if remote_address and dev.uniq.upper() == remote_address.upper():
                    dev.close()
                    continue
                set_mask(dev.fd, E.EV_SYN, [E.EV_KEY])
                set_mask(dev.fd, E.EV_KEY, high)
                # 丢弃安装过滤之前排队的事件。
                while dev.read_one() is not None:
                    pass
            except OSError:
                dev.close()
                continue
            notifier = QSocketNotifier(dev.fd, QSocketNotifier.Type.Read, window)
            self.devices[dev.fd] = (notifier, dev)

            def ready(*_, device=dev, allowed=frozenset(high)):
                try:
                    for event in device.read():
                        if (window.isActive() and event.type == E.EV_KEY and event.value == 1
                                and event.code in allowed):
                            pressed(BY_CODE[event.code])
                except BlockingIOError:
                    pass
                except OSError:
                    self.remove(device.fd)
            notifier.activated.connect(ready)

    def remove(self, fd):
        pair = self.devices.pop(fd, None)
        if pair:
            notifier, device = pair
            notifier.setEnabled(False)
            notifier.deleteLater()
            device.close()

    def close(self):
        for fd in list(self.devices):
            self.remove(fd)
