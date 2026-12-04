"""普通键动作与手势判定，时间单位为秒，时间源须单调递增。"""
from .core import chord
from .mapping import ALL_KEYS

GESTURES = ("single", "double", "long")
DOUBLE = .250
LONG = .550


def actions_from(value):
    if not isinstance(value, dict) or set(value) - ALL_KEYS:
        raise ValueError("配置包含未知的遥控器按键")
    result = {}
    for key, actions in value.items():
        if not isinstance(actions, dict) or set(actions) - set(GESTURES):
            raise ValueError("配置包含未知手势")
        if any(not isinstance(value, str) for value in actions.values()):
            raise ValueError("快捷键应为按键名称或组合键")
        if actions:
            result[key] = {gesture: " + ".join(chord(shortcut)) for gesture, shortcut in actions.items()}
    return result


class Gesture:
    def __init__(self, actions, emit):
        self.actions = actions
        self.emit = emit
        self.down = None
        self.wait = None
        self.second = False
        self.long_fired = False

    def fire(self, gesture):
        if gesture in self.actions:
            self.emit(self.actions[gesture])

    def advance(self, now):
        if self.wait is not None and now >= self.wait:
            self.wait = None
            self.fire("single")
        if self.down is not None and "long" in self.actions and not self.long_fired and now >= self.down + LONG:
            self.long_fired = True
            self.fire("long")

    def deadline(self):
        if self.down is not None and "long" in self.actions and not self.long_fired:
            return self.down + LONG
        return self.wait

    def event(self, value, now):
        self.advance(now)
        if value == 1 and self.down is None:
            self.second = self.wait is not None
            self.wait = None
            self.down = now
            self.long_fired = False
            if set(self.actions) == {"single"}:
                self.fire("single")
        elif value == 0 and self.down is not None:
            self.down = None
            if self.long_fired or set(self.actions) == {"single"}:
                return
            if self.second:
                self.fire("double")
            elif "double" in self.actions:
                self.wait = now + DOUBLE
            else:
                self.fire("single")
