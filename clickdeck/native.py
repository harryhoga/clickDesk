"""所选蓝牙遥控器的原生 evdev 输入、手势识别与 uinput 输出。"""
import fcntl
import hashlib
import math
import struct
import time
from pathlib import Path

from evdev import InputDevice, UInput, ecodes as E
from gi.repository import GLib

from .core import chord
from .keycodes import BY_CODE, LINUX_KEYS
from .gestures import Gesture
from .mapping import CODES


def device_id(device):
    # 与既有实体键学习记录兼容，蓝牙地址由打开设备时单独核对。
    value = str(device.capabilities(absinfo=False)) + device.name
    return hashlib.md5(value.encode(), usedforsecurity=False).hexdigest()


def open_remote(address):
    result = []
    try:
        for entry in Path("/sys/class/input").glob("event*"):
            try:
                uniq = (entry / "device/uniq").read_text().strip().upper()
                if not address or uniq != address.upper():
                    continue
                dev = InputDevice("/dev/input/" + entry.name)
            except FileNotFoundError:
                continue
            if dev.uniq.upper() == uniq and dev.info.bustype == E.BUS_BLUETOOTH and E.EV_KEY in dev.capabilities():
                result.append(dev)
            else:
                dev.close()
        if not result:
            raise ValueError("未找到所选蓝牙遥控器的实体按键，请检查连接与设备读取权限")
        return result
    except Exception:
        for dev in result:
            dev.close()
        raise


def bindings_for(supported, learned):
    bindings = {}
    for key, code in CODES.items():
        origins = [origin for origin, codes in supported.items() if code in codes]
        if len(origins) == 1:
            bindings[key] = (origins[0], code)
    for key, (origin, code) in learned.items():
        bindings.pop(key, None)
        if code in supported.get(origin, ()):
            bindings[key] = (origin, code)
    return bindings


def output_codes(shortcut):
    names = {"Control_L": "LEFTCTRL", "Control_R": "RIGHTCTRL", "Super_L": "LEFTMETA",
             "Super_R": "RIGHTMETA", "Alt_L": "LEFTALT", "Alt_R": "RIGHTALT",
             "Shift_L": "LEFTSHIFT", "Shift_R": "RIGHTSHIFT", "Return": "ENTER",
             "XF86AudioLowerVolume": "VOLUMEDOWN", "XF86AudioRaiseVolume": "VOLUMEUP",
             "XF86AudioMute": "MUTE", "Escape": "ESC", "Page_Up": "PAGEUP", "Page_Down": "PAGEDOWN"}
    return [LINUX_KEYS[k] if k in LINUX_KEYS else E.ecodes["KEY_" + names.get(k, k.upper())]
            for k in chord(shortcut)]


class NativeRemote:
    def __init__(self, address, learned, actions, learned_event, lost):
        self.devices = open_remote(address)
        self.handles = []
        self.timer = 0
        self.states = {}
        self.copies = {}
        self.suppressed = set()
        self.forwarded = set()
        self.output = None
        self.learned_event = learned_event
        self.lost = lost
        try:
            self.supported = {device_id(d): d.capabilities()[E.EV_KEY] for d in self.devices}
            self.configure(learned, actions)
            self.output = UInput({E.EV_KEY: sorted(BY_CODE)}, name="ClickDeck Shortcuts",
                                 phys="clickdeck/shortcuts", bustype=E.BUS_VIRTUAL)
            for dev in self.devices:
                origin = device_id(dev)
                self.copies[dev.fd] = UInput.from_device(dev, name="ClickDeck " + dev.name,
                                                         phys="clickdeck/passthrough", bustype=E.BUS_VIRTUAL)
                # Linux EVIOCSCLOCKID，让排队的按键沿用实体事件时间。
                fcntl.ioctl(dev.fd, 0x400445a0, struct.pack("i", time.CLOCK_MONOTONIC))
                dev.grab()
                self.handles.append(GLib.io_add_watch(dev.fd, GLib.PRIORITY_DEFAULT,
                    GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self.ready, dev, origin))
        except Exception:
            self.close()
            raise

    def configure(self, learned, actions):
        bindings = bindings_for(self.supported, learned)
        states = {}
        for key, mapping in actions.items():
            if key in bindings:
                binding = bindings[key]
                if binding in states:
                    raise ValueError("两个按钮使用了同一个实体键，请重新检测")
                states[binding] = Gesture(mapping, self.emit)
        self.suppressed.update(binding for binding, state in self.states.items() if state.down is not None)
        self.bindings, self.states = bindings, states
        self.schedule()

    def schedule(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        deadlines = [d for state in self.states.values() if (d := state.deadline()) is not None]
        if deadlines:
            delay = max(1, math.ceil((min(deadlines) - time.monotonic()) * 1000))
            self.timer = GLib.timeout_add(delay, self.tick, priority=GLib.PRIORITY_DEFAULT_IDLE)

    def emit(self, shortcut):
        codes = output_codes(shortcut)
        for code in codes:
            self.output.write(E.EV_KEY, code, 1)
            self.output.syn()
        for code in reversed(codes):
            self.output.write(E.EV_KEY, code, 0)
            self.output.syn()

    def tick(self):
        self.timer = 0
        try:
            now = time.monotonic()
            for state in self.states.values():
                state.advance(now)
        except OSError as exc:
            return self.fail(str(exc))
        self.schedule()
        return False

    def fail(self, reason):
        self.close()
        self.lost(reason)
        return False

    def ready(self, fd, condition, dev, origin):
        if condition & (GLib.IO_ERR | GLib.IO_HUP):
            return self.fail("遥控器已断开")
        try:
            for event in dev.read():
                if event.type == E.EV_SYN and event.code == E.SYN_DROPPED:
                    return self.fail("设备事件溢出，正在重新连接")
                if event.type == E.EV_KEY:
                    binding = (origin, event.code)
                    if event.value == 1 and self.learned_event(binding):
                        self.suppressed.add(binding)
                    if binding in self.suppressed:
                        if event.value == 0:
                            self.suppressed.discard(binding)
                        continue
                    state = self.states.get(binding)
                    if binding not in self.forwarded and state:
                        state.event(event.value, event.timestamp())
                        self.schedule()
                        continue
                    if event.value == 1:
                        self.forwarded.add(binding)
                    elif event.value == 0:
                        self.forwarded.discard(binding)
                self.copies[dev.fd].write_event(event)
        except BlockingIOError:
            pass
        except OSError as exc:
            return self.fail(str(exc))
        return True

    def close(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        for handle in self.handles:
            GLib.source_remove(handle)
        self.handles.clear()
        for dev in self.devices:
            dev.close()
        self.devices.clear()
        for copy in self.copies.values():
            copy.close()
        self.copies.clear()
        if self.output:
            self.output.close()
            self.output = None
