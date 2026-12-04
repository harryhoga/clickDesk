"""原生按键检测、手势配置与方案切换。"""
import errno
import os

from gi.repository import GLib

from .gestures import actions_from, GESTURES
from .mapping import ALL_KEYS
from .native import NativeRemote


class NativeLearn:
    def __init__(self, finish):
        self.finish = finish
        self.timer = GLib.timeout_add_seconds(8, self.timeout)

    def timeout(self):
        self.finish(None)
        return False

    def close(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0


class NativeSettings:
    def __init__(self, bridge):
        self.bridge = bridge
        self.remote = None
        self.error = ""
        self.sleeping = False

    @property
    def profile(self):
        return self.bridge.profile

    def stop(self):
        if self.remote:
            self.remote.close()
            self.remote = None
        if isinstance(self.bridge.learner, NativeLearn):
            self.bridge.learner.finish(None)

    def lost(self, reason):
        self.remote = None
        self.error = reason
        if isinstance(self.bridge.learner, NativeLearn):
            self.bridge.learner.finish(None)
        self.bridge.Changed()

    def detected(self, binding):
        learner = self.bridge.learner
        if isinstance(learner, NativeLearn):
            learner.finish(list(binding))
            return True
        return False

    def refresh(self):
        supported = os.environ.get("XDG_SESSION_TYPE") == "x11"
        if self.sleeping or not supported or not self.bridge.remotes.get(self.bridge.address, {}).get("connected"):
            self.stop()
            self.error = "" if supported else "按键映射需要 X11 会话"
            return
        if self.remote:
            return
        try:
            self.remote = NativeRemote(self.bridge.address, self.profile.get("learned", {}),
                                       self.profile.get("gestures", {}), self.detected, self.lost)
            self.error = ""
        except PermissionError:
            self.error = "请检查遥控器输入设备和 /dev/uinput 的访问权限"
        except OSError as exc:
            self.error = ("遥控器正被其他映射程序占用，请释放此设备；咔嗒会自动重试"
                          if exc.errno == errno.EBUSY else str(exc))
        except Exception as exc:
            self.error = str(exc)

    def describe(self):
        return dict(native=True, keys=list(self.remote.bindings) if self.remote else [],
                    gestures=self.profile.get("gestures", {}), undo="previousGestures" in self.profile,
                    status="原生手势已连接" if self.remote else self.error or "等待遥控器连接")

    def save(self, actions):
        previous = self.profile.get("gestures", {})
        actions = actions_from(actions)
        if self.remote:
            self.remote.configure(self.profile.get("learned", {}), actions)
        try:
            self.bridge.update_profile(gestures=actions, previousGestures=previous)
        except Exception:
            if self.remote:
                self.remote.configure(self.profile.get("learned", {}), previous)
            raise

    def select_layout(self, name, create):
        name = name.strip()
        if not name or len(name) > 32:
            raise ValueError("请输入 1 至 32 个字符的方案名称")
        layouts = dict(self.profile.get("layouts", {}))
        current = self.profile.get("layout", "全局")
        layouts[current] = self.profile.get("gestures", {})
        if create:
            if name in layouts:
                raise ValueError("此名称已存在")
            layouts[name] = layouts[current]
        if name not in layouts:
            raise ValueError("方案不存在")
        actions = actions_from(layouts[name])
        if self.remote:
            self.remote.configure(self.profile.get("learned", {}), actions)
        try:
            self.bridge.update_profile(layouts=layouts, layout=name, gestures=actions,
                                       previousGestures=layouts[current])
        except Exception:
            if self.remote:
                self.remote.configure(self.profile.get("learned", {}), layouts[current])
            raise

    def edit(self, key, gesture, shortcut):
        if key not in ALL_KEYS or gesture not in GESTURES:
            raise ValueError("请选择普通键和手势")
        if shortcut and (not self.remote or key not in self.remote.bindings):
            raise ValueError("请先检测此实体键")
        actions = dict(self.profile.get("gestures", {}))
        row = dict(actions.get(key, {}))
        if shortcut:
            row[gesture] = shortcut
        else:
            row.pop(gesture, None)
        actions[key] = row
        self.save(actions)
