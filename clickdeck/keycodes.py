"""在普通按键映射和 X11 快捷键之间共用 Linux 键名。"""
from evdev import ecodes as E

# KEY_MIN_INTERESTING 与 KEY_MUTE 数值相同，其余几项为范围标志或未知事件。
_MARKERS = {"KEY_RESERVED", "KEY_UNKNOWN", "KEY_MAX", "KEY_CNT", "KEY_MIN_INTERESTING"}
LINUX_KEYS = {name: code for name, code in E.ecodes.items()
              if name.startswith("KEY_") and name not in _MARKERS and code in E.keys}
BY_CODE = {}
for name, code in LINUX_KEYS.items():
    BY_CODE.setdefault(code, name)

LABELS = {
    "KEY_PREVIOUSSONG": "上一曲", "KEY_NEXTSONG": "下一曲", "KEY_PLAYPAUSE": "播放／暂停",
    "KEY_PLAY": "播放", "KEY_PAUSECD": "暂停播放", "KEY_STOPCD": "停止播放",
    "KEY_BRIGHTNESSDOWN": "屏幕亮度减小", "KEY_BRIGHTNESSUP": "屏幕亮度增大",
    "KEY_KBDILLUMDOWN": "键盘背光减弱", "KEY_KBDILLUMUP": "键盘背光增强",
    "KEY_KBDILLUMTOGGLE": "切换键盘背光", "KEY_SWITCHVIDEOMODE": "切换显示输出",
    "KEY_TOUCHPAD_TOGGLE": "切换触控板", "KEY_MICMUTE": "麦克风静音",
    "KEY_VOLUMEDOWN": "音量减小", "KEY_VOLUMEUP": "音量增大", "KEY_MUTE": "静音",
    "KEY_SYSRQ": "截屏（SysRq）", "KEY_CALC": "计算器", "KEY_SEARCH": "搜索",
}


def x11_code(symbol, resolve):
    if symbol in LINUX_KEYS:
        # Xorg 的 evdev 键位表从 X 键码 8 开始，核心键码最大为 255。
        code = LINUX_KEYS[symbol] + 8
        return code if code <= 255 else 0
    return resolve(symbol)
