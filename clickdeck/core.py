"""配置持久化和与桌面后端无关的按住状态机。"""
import json
import os
import re
import tempfile
from pathlib import Path

from .keycodes import LINUX_KEYS

MODS = ("Control_L", "Shift_L", "Alt_L", "Super_L", "Control_R", "Shift_R", "Alt_R", "Super_R")
MEDIA = {"XF86AudioLowerVolume": "音量减小", "XF86AudioRaiseVolume": "音量增大", "XF86AudioMute": "静音"}
SPECIAL = set(MEDIA) | {"space", "BackSpace", "Escape", "Tab", "Return", "Delete", "Left", "Right",
           "Up", "Down", "Home", "End", "Page_Up", "Page_Down", "Insert", "Menu"}


def config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "clickdeck"


def atomic(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        try:
            json.dump(value, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def read(path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def chord(value):
    keys = [s.strip() for s in value.split("+")]
    if not 1 <= len(keys) <= 5 or len(set(keys)) != len(keys):
        raise ValueError("请输入一个有效的组合键")
    if any(s not in MODS for s in keys[:-1]):
        raise ValueError("修饰键应放在组合键前面")
    key = keys[-1]
    if key not in LINUX_KEYS and key not in SPECIAL and key not in MODS and not re.fullmatch(r"[a-z0-9]|F(?:[1-9]|1[0-9]|2[0-4])", key):
        raise ValueError("此键暂未支持")
    return keys


class Hold:
    def __init__(self, keyboard, report, record=lambda codes: None):
        self.record = record
        self.keyboard = keyboard
        self.report = report
        self.streaming = False
        self.owned = []

    def start(self, keys):
        if self.streaming:
            return
        self.streaming = True
        self.report("收到开始")
        try:
            codes = self.keyboard.prepare(keys())
            for code in codes:
                self.owned.append(code)
                self.record(self.owned)
                self.keyboard.press(code)
            self.report("已注入组合键")
        except Exception as exc:
            self.report(str(exc))
            self.release()

    def release(self):
        if not self.owned:
            return True
        remaining = []
        for code in reversed(self.owned):
            try:
                if self.keyboard.physical(code):
                    remaining.append(code)
                else:
                    self.keyboard.release(code)
            except Exception:
                remaining.append(code)
        if self.owned and not remaining:
            self.report("已释放")
        self.owned = remaining[::-1]
        self.record(self.owned)
        return not self.owned

    def end(self):
        if self.streaming:
            self.report("收到结束")
        self.streaming = False
        self.release()
