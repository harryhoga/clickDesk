"""在设置窗口的 X11 连接上保留听写快捷键的真实按住语义。"""
import ctypes

from PySide6.QtCore import QAbstractNativeEventFilter

from .core import MODS, chord
from .keycodes import x11_code


class DictationKeyFilter(QAbstractNativeEventFilter):
    def __init__(self, app, model):
        super().__init__()
        self.app = app
        self.model = model
        self.display = app.nativeInterface().display()
        self.lib = ctypes.CDLL("libX11.so.6")
        display = ctypes.c_void_p
        flag = ctypes.POINTER(ctypes.c_int)
        self.lib.XkbGetDetectableAutoRepeat.argtypes = [display, flag]
        self.lib.XkbSetDetectableAutoRepeat.argtypes = [display, ctypes.c_int, flag]
        self.lib.XStringToKeysym.argtypes = [ctypes.c_char_p]
        self.lib.XStringToKeysym.restype = ctypes.c_ulong
        self.lib.XKeysymToKeycode.argtypes = [display, ctypes.c_ulong]
        self.lib.XkbKeysymToModifiers.argtypes = [display, ctypes.c_ulong]
        self.held = None
        self.previous_mode = False
        self.modifier_masks = {name: self.lib.XkbKeysymToModifiers(self.display, self.symbol(name))
                               for name in MODS}
        self.modifiers = 0
        for mask in self.modifier_masks.values():
            self.modifiers |= mask
        app.focusObjectChanged.connect(self.reset)
        app.aboutToQuit.connect(self.reset)

    def symbol(self, name):
        return self.lib.XStringToKeysym(name.encode("ascii"))

    def reset(self, *_):
        if self.held is not None:
            if not self.previous_mode:
                self.lib.XkbSetDetectableAutoRepeat(self.display, 0, None)
            self.held = None

    def matches(self, code, state):
        field = self.app.focusObject()
        if field is None or field.objectName() != "dictationTestField":
            return False
        shortcut = self.model.state.get("profile", {}).get("shortcut", "")
        if not shortcut:
            return False
        keys = chord(shortcut)
        target = x11_code(keys[-1], lambda name: self.lib.XKeysymToKeycode(self.display, self.symbol(name)))
        required = 0
        for key in keys[:-1]:
            required |= self.modifier_masks[key]
        return code == target and state & self.modifiers == required

    def nativeEventFilter(self, event_type, message):
        if event_type != b"xcb_generic_event_t":
            return False, 0
        address = int(message)
        # xcb_key_press_event_t 和 xcb_key_release_event_t 使用相同布局。
        kind = ctypes.c_uint8.from_address(address).value & 0x7f
        if kind not in (2, 3):
            return False, 0
        code = ctypes.c_uint8.from_address(address + 1).value
        if self.held is not None:
            if code == self.held:
                if kind == 2:
                    return True, 0
                self.reset()
            return False, 0
        if kind == 2 and self.matches(code, ctypes.c_uint16.from_address(address + 28).value):
            supported = ctypes.c_int()
            self.previous_mode = bool(self.lib.XkbGetDetectableAutoRepeat(self.display, ctypes.byref(supported)))
            if supported.value and self.lib.XkbSetDetectableAutoRepeat(self.display, 1, ctypes.byref(supported)):
                self.held = code
        return False, 0


def protect_test_field(app, model):
    if app.platformName() == "xcb" and app.nativeInterface().display():
        guard = DictationKeyFilter(app, model)
        app.installNativeEventFilter(guard)
        return guard
    return None
