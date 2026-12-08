"""按需加载的 Qt Quick 设置窗口。"""
import json
import os
import dbus
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot, Qt
from PySide6.QtDBus import QDBusConnection, QDBusMessage, QDBusPendingCallWatcher
from PySide6.QtGui import QGuiApplication, QIcon, QWindow
from PySide6.QtQml import QQmlApplicationEngine

from . import blueman
from .core import MEDIA, SPECIAL, atomic
from .gestures import actions_from
from .keycodes import BY_CODE, LABELS
from .platform import NAME, PATH


class Model(QObject):
    changed = Signal()
    feedback = Signal(str)
    extendedPressed = Signal(str)
    actionFailed = Signal(str)
    busyChanged = Signal()
    bluemanFinished = Signal(str)

    def __init__(self):
        super().__init__()
        self.extended = None
        self.state = {}
        self.bus = QDBusConnection.sessionBus()
        self.bus.connect(NAME, PATH, NAME, "Changed", self, "1refresh()")
        self.pending = False
        self.loading = False
        self.dirty = False
        self.recovery = {}
        self.bluemanFinished.connect(self.finishBlueman)

    @Property("QVariantMap", notify=changed)
    def snapshot(self):
        return self.state

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self.pending

    def call(self, method, args, callback):
        message = QDBusMessage.createMethodCall(NAME, PATH, NAME, method)
        message.setArguments(args)
        watcher = QDBusPendingCallWatcher(self.bus.asyncCall(message, 24000), self)

        def done():
            reply = watcher.reply()
            failed = reply.type() == QDBusMessage.MessageType.ErrorMessage
            callback(None if failed else reply.arguments()[0], reply.errorMessage())
            watcher.deleteLater()

        watcher.finished.connect(done)

    @Slot()
    def refresh(self):
        if self.loading:
            self.dirty = True
            return
        self.loading = True

        def done(result, error):
            self.loading = False
            new_state = json.loads(result) if result else {"error": "后台未连接，请启动 clickdeck --daemon。"}
            if new_state != self.state:
                self.state = new_state
                self.changed.emit()
            if self.dirty:
                self.dirty = False
                self.refresh()
        self.call("Snapshot", [], done)

    @Slot(str, str)
    def act(self, op, payload):
        if self.pending:
            return
        self.pending = True
        self.busyChanged.emit()

        def done(result, error):
            self.pending = False
            self.busyChanged.emit()
            if result or error:
                self.actionFailed.emit(op)
            self.feedback.emit(str(result or error or "已完成"))
            self.refresh()
        self.call("Action", [op, payload], done)

    @Slot(bool, str)
    def restartWithBlueman(self, with_audio, address):
        if self.pending:
            return
        self.pending = True
        self.busyChanged.emit()
        self.recovery = {"蓝牙配对助手": None}
        if with_audio:
            self.recovery["遥控器音频"] = None
            self.call("Action", ["restart_audio", json.dumps({"address": address})],
                      lambda result, error: self.finishRecovery("遥控器音频", str(result or error or "")))

        def restart_applet():
            # 桌面助手独立重启，等待其退出期间后台仍可处理按键释放。
            try:
                bus = dbus.SessionBus(private=True)
                try:
                    blueman.restart(bus)
                finally:
                    bus.close()
            except Exception as exc:
                self.bluemanFinished.emit(str(exc))
            else:
                self.bluemanFinished.emit("")

        threading.Thread(target=restart_applet, daemon=False).start()

    @Slot(str)
    def finishBlueman(self, error):
        self.finishRecovery("蓝牙配对助手", error)

    def finishRecovery(self, component, error):
        self.recovery[component] = error
        if None in self.recovery.values():
            return
        self.pending = False
        self.busyChanged.emit()
        self.feedback.emit("；".join(f"{name}重启失败：{message}" if message else f"{name}已重启"
                                    for name, message in self.recovery.items()))
        self.refresh()

    @Slot(str)
    def launch(self, target):
        programs = {"bluetooth": [("blueman-manager",), ("cinnamon-settings", "bluetooth")],
                    "ime": [("fcitx5-configtool",)]}
        for args in programs.get(target, []):
            if shutil.which(args[0]):
                subprocess.Popen(args, start_new_session=True)
                return
        self.feedback.emit("未找到对应的桌面工具，请检查安装。")

    @Slot(QWindow, bool, result=bool)
    def grabRecorderKeyboard(self, window, enabled):
        if enabled and (QGuiApplication.platformName() != "xcb" or not window.isActive()):
            return False
        if not enabled and self.extended:
            self.extended.close()
            self.extended = None
        return window.setKeyboardGrabEnabled(enabled)

    @Slot(QWindow)
    def watchExtendedKeys(self, window):
        from .extended_keys import ExtendedKeys
        if self.extended is None and window.isActive():
            self.extended = ExtendedKeys(window, self.state.get("selected", ""), self.extendedKey)

    def extendedKey(self, symbol):
        modifiers = QGuiApplication.queryKeyboardModifiers().value
        self.extendedPressed.emit(self.combine(symbol, modifiers))

    @Slot()
    def endRecording(self):
        # 即使开始录入的请求尚未返回，也按同一总线连接的发送顺序结束录入。
        def done(result, error):
            if result or error:
                self.feedback.emit(str(result or error))
        self.call("Action", ["end_record", "{}"], done)

    @Slot(QUrl, bool)
    def layoutFile(self, url, exporting):
        try:
            if not url.isLocalFile() or not self.state.get("nativeGesturesOnly") or not self.state.get("selected"):
                raise ValueError("请先选择遥控器，再选择本地方案文件")
            path = Path(url.toLocalFile())
            if exporting:
                atomic(path, {"version": 1, "actions": self.state["mapping"]["gestures"]})
                self.feedback.emit("已导出按键方案")
            else:
                if path.stat().st_size > 65536:
                    raise ValueError("按键方案文件过大")
                data = json.loads(path.read_text())
                if data["version"] != 1:
                    raise ValueError("不支持此方案版本")
                self.act("gesture_set", json.dumps({"actions": actions_from(data["actions"])}))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            self.feedback.emit(str(exc))

    @Slot(str, result=str)
    def keyLabel(self, shortcut):
        names = {**LABELS, **MEDIA, "Alt_L": "Alt", "Super_L": "Super", "Control_L": "Ctrl", "Shift_L": "Shift",
                 "BackSpace": "退格", "Return": "Enter", "Down": "↓", "Up": "↑", "Left": "←", "Right": "→",
                 "KEY_UP": "↑", "KEY_DOWN": "↓"}
        return " + ".join(names.get(part, part) for part in shortcut.split(" + "))

    @Slot(int, int, int, result=str)
    def shortcut(self, key, modifiers, scan=0):
        K = Qt.Key
        primary = {K.Key_Control: "Control_L", K.Key_Shift: "Shift_L", K.Key_Alt: "Alt_L",
                   K.Key_Meta: "Super_L", K.Key_Backtab: "Tab", K.Key_Backspace: "BackSpace", K.Key_Enter: "Return",
                   K.Key_PageUp: "Page_Up", K.Key_PageDown: "Page_Down", K.Key_Space: "space"}
        primary.update({K.Key_VolumeDown: "XF86AudioLowerVolume", K.Key_VolumeUp: "XF86AudioRaiseVolume",
                        K.Key_VolumeMute: "XF86AudioMute"})
        for name in SPECIAL:
            enum = getattr(K, "Key_" + name, None)
            if enum is not None:
                primary.setdefault(enum, name)
        symbol = primary.get(key)
        if not symbol and K.Key_F1 <= key <= K.Key_F24:
            symbol = f"F{key - K.Key_F1 + 1}"
        if not symbol and (48 <= key <= 57 or 65 <= key <= 90):
            symbol = chr(key).lower()
        if not symbol:
            symbol = BY_CODE.get(scan - 8)
        if not symbol:
            return ""
        return self.combine(symbol, modifiers)

    @staticmethod
    def combine(symbol, modifiers):
        M = Qt.KeyboardModifier
        mods = [(M.ControlModifier, "Control_L"), (M.AltModifier, "Alt_L"),
                (M.ShiftModifier, "Shift_L"), (M.MetaModifier, "Super_L")]
        keys = [name for mask, name in mods if modifiers & mask.value]
        if symbol not in keys:
            keys.append(symbol)
        return " + ".join(keys)


def choose_input_context():
    # 随包 Qt 的 IBus 插件可连接 Fcitx5 提供的同一输入法会话。
    if os.environ.get("QT_IM_MODULE", "") not in ("", "fcitx", "fcitx5"):
        return
    try:
        bus = dbus.SessionBus()
        if bus.get_name_owner("org.freedesktop.IBus") == bus.get_name_owner("org.fcitx.Fcitx5"):
            os.environ["QT_IM_MODULE"] = "ibus"
    except dbus.DBusException:
        pass


def main():
    # 从 Snap 终端启动时，让系统 GTK 在宿主机目录查找桌面模块。
    if Path(os.environ.get("GTK_EXE_PREFIX", "")).is_relative_to("/snap"):
        os.environ.pop("GTK_EXE_PREFIX")
    choose_input_context()
    app = QGuiApplication(sys.argv)
    app.setApplicationName("ClickDeck")
    app.setDesktopFileName("io.github.ClickDeck")
    assets = Path(__file__).parent / "qml"
    app.setWindowIcon(QIcon(str(assets / "clickdeck.svg")))
    connection = QDBusConnection.sessionBus()
    settings_name = "io.github.ClickDeck.Settings"
    if connection.isConnected() and not connection.registerService(settings_name):
        message = QDBusMessage.createMethodCall(settings_name, "/Settings", "", "Present")
        connection.asyncCall(message)
        return 0
    model = Model()
    from .test_field import protect_test_field
    key_filter = protect_test_field(app, model)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("controller", model)
    engine.load(QUrl.fromLocalFile(str(assets / "Main.qml")))
    if not engine.rootObjects():
        return 1
    class SettingsWindow(QObject):
        @Slot()
        def Present(self):
            window = engine.rootObjects()[0]
            window.showNormal()
            window.raise_()
            window.requestActivate()

        @Slot()
        def Quit(self):
            timer.stop()
            app.quit()

    settings_window = SettingsWindow()
    connection.registerObject("/Settings", settings_window, QDBusConnection.RegisterOption.ExportAllSlots)
    model.refresh()
    timer = QTimer()
    timer.setInterval(5000)
    timer.timeout.connect(model.refresh)
    timer.start()
    return app.exec()
