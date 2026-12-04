"""服务意外退出后的持键清理。"""
import os
from pathlib import Path

from .core import atomic, read
from .platform import Keyboard


def ledger():
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    return Path(runtime) / "clickdeck-held.json" if runtime else None


def record(codes):
    path = ledger()
    if not path:
        return
    if codes:
        atomic(path, dict(display=os.environ.get("DISPLAY"), codes=codes))
    else:
        path.unlink(missing_ok=True)


def recover_keys():
    from Xlib import display
    path = ledger()
    if not path or not path.exists():
        return
    held = read(path, {})
    if held.get("display") != os.environ.get("DISPLAY"):
        return
    keyboard = Keyboard()
    keyboard.x = display.Display()
    remaining = list(held["codes"])
    try:
        for code in reversed(held["codes"]):
            if not keyboard.physical(code):
                keyboard.release(code)
                remaining.remove(code)
                record(remaining)
    finally:
        keyboard.x.close()
