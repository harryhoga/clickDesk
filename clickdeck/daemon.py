"""普通用户会话中的设备服务，独立于 Qt。"""
import copy
import json
import os
import signal
import time
from collections import deque

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

from . import blueman
from .core import Hold, atomic, chord, config_dir, read
from .pairing import PairingMonitor
from .native_settings import NativeLearn, NativeSettings
from .recovery import ledger, record, recover_keys
from .platform import (ATV, ATV_PATH, NAME, PATH, UNIT, Keyboard, audio, devices,
                       current_engine, optional, run, unit)


class Bridge(dbus.service.Object):
    def __init__(self, bus, loop):
        self.bus = bus
        self.loop = loop
        self.path = config_dir() / "config.json"
        self.cfg = read(self.path, {"version": 1, "selected": "", "profiles": {}})
        if self.cfg.get("version") != 1:
            raise RuntimeError("不支持此配置版本")
        if "trial" in self.cfg:
            # 旧版的 armed 已记录听写开关，只移除旧程序的恢复记录。
            del self.cfg["trial"]
            atomic(self.path, self.cfg)
        self.events = deque(maxlen=16)
        self.sources = {}
        self.remotes = {}
        self.input_sources = []
        self.source_default = ""
        self.engine = ""
        self.learner = None
        self.native = NativeSettings(self)
        self.learn_request = ""
        self.learn_succeeded = False
        self.learn_key = ""
        self.learn_message = ""
        self.inhibit = 0
        self.deadline = 0
        self.owner = None
        self.wait_end = False
        self.ending = False
        self.record_owner = None
        recover_keys()
        self.hold = Hold(Keyboard(), self.report, record)
        super().__init__(bus, PATH)
        bus.add_signal_receiver(self.mic, signal_name="MicStateChanged", dbus_interface=ATV,
                                path=ATV_PATH, sender_keyword="sender")
        bus.add_signal_receiver(self.owner_changed, signal_name="NameOwnerChanged",
                                dbus_interface="org.freedesktop.DBus", bus_name="org.freedesktop.DBus")
        try:
            dbus.SystemBus().add_signal_receiver(
                self.sleep_changed, signal_name="PrepareForSleep", dbus_interface="org.freedesktop.login1.Manager",
                bus_name="org.freedesktop.login1", path="/org/freedesktop/login1")
        except dbus.DBusException:
            pass
        self.pairing = PairingMonitor(self.Changed)
        self.refresh()
        if self.autostart and self.cfg.get("managed_audio") and not self.sources:
            if unit("is-active", "atvvoice", False) not in ("active", "activating"):
                optional("systemctl", "--user", "start", "--no-block", "clickdeck-audio.service")
        GLib.timeout_add(250, self.tick)
        GLib.timeout_add_seconds(4, self.refresh)

    def save(self, **changes):
        data = {**self.cfg, **changes}
        atomic(self.path, data)
        self.cfg = data

    def report(self, message):
        self.events.append(time.strftime("%H:%M:%S") + "  " + str(message))
        self.Changed()

    @dbus.service.signal(NAME, signature="")
    def Changed(self):
        pass

    @property
    def address(self):
        return self.cfg["selected"]

    @property
    def profile(self):
        return self.cfg["profiles"].get(self.address, {})

    def update_profile(self, **items):
        profiles = copy.deepcopy(self.cfg["profiles"])
        profiles.setdefault(self.address, {}).update(items)
        self.save(profiles=profiles)

    def target(self):
        return next(((n, a) for n, a in self.sources.items() if a["address"] == self.address), ("", {}))

    def refresh(self):
        if not os.environ.get("DISPLAY") or not os.environ.get("XDG_SESSION_TYPE"):
            for line in optional("systemctl", "--user", "show-environment").splitlines():
                key, _, value = line.partition("=")
                if key in ("DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE") and value:
                    os.environ.setdefault(key, value)
        try:
            self.remotes = devices()
            self.bluez_ok = True
        except (OSError, dbus.DBusException):
            self.remotes = {}
            self.bluez_ok = False
        self.pairing.configure(self.address, self.remotes.get(self.address, {}))
        self.native.refresh()
        self.sources = audio(self.bus)
        name, info = self.target()
        try:
            owner = str(self.bus.get_name_owner(name)) if name else None
        except dbus.DBusException:
            owner = None
        if self.owner != owner:
            self.hold.end()
            self.wait_end = info.get("state") == "streaming"
        self.owner = owner
        self.input_sources = [s.split("\t")[1] for s in optional("pactl", "list", "short", "sources").splitlines()
                              if "\t" in s]
        self.source_default = optional("pactl", "get-default-source")
        self.engine = current_engine(self.bus)
        if not self.remotes.get(self.address, {}).get("connected"):
            self.hold.end()
        self.autostart = unit("is-enabled", UNIT, False) == "enabled"
        self.Changed()
        return True

    def sleep_changed(self, sleeping):
        self.cancel_hold()
        self.wait_end = True
        if hasattr(self, "native"):
            self.native.sleeping = bool(sleeping)
            if sleeping:
                self.native.stop()
        if not sleeping:
            self.refresh()
            self.wait_end = self.target()[1].get("state") == "streaming"

    def owner_changed(self, name, old, new):
        if old and old == self.record_owner and not new:
            self.inhibit = 0
            self.record_owner = None
            self.cancel_hold()
            if self.learner:
                self.learner.close()
                self.learner = None
        if name.startswith("org.atvvoice."):
            if old and self.owner == old:
                self.owner = None
                self.hold.end()
            GLib.idle_add(self.refresh_once)

    def refresh_once(self):
        self.refresh()
        return False

    def check(self, focused=True):
        _, info = self.target()
        if os.environ.get("XDG_SESSION_TYPE") != "x11":
            raise ValueError("当前会话无法进行 X11 快捷键注入")
        if not self.remotes.get(self.address, {}).get("connected") or not info.get("hold"):
            raise ValueError("请连接遥控器并使用按住模式的 ATVVoice")
        if not self.profile.get("shortcut"):
            raise ValueError("请先录入并保存输入法快捷键")
        if info["source"] not in self.input_sources:
            raise ValueError("虚拟麦克风不可用")
        if optional("pactl", "get-default-source") != info["source"]:
            raise ValueError("请在语音页选择遥控器作为默认麦克风")
        if focused and current_engine(self.bus) != "wetypex":
            raise ValueError("当前输入法须为 WeTypeX")
        return chord(self.profile["shortcut"])

    def mic(self, state, sender=None):
        if self.ending or sender != self.owner:
            return
        if state != "streaming":
            self.wait_end = False
            self.hold.end()
            return
        if self.wait_end or self.hold.streaming or self.hold.owned or not self.cfg.get("armed"):
            return
        self.wait_end = True
        if self.inhibit > time.monotonic():
            return
        if ledger() and ledger().exists():
            recover_keys()
            if ledger().exists():
                self.report("实体键尚未松开，本次跳过")
                return
        self.deadline = time.monotonic() + 90
        self.hold.start(self.check)

    def tick(self):
        if self.hold.streaming and time.monotonic() >= self.deadline:
            self.cancel_hold()
            self.report("已超时，等待遥控器松开")
        if self.hold.owned and not self.hold.streaming:
            self.hold.release()
        if self.ending and not self.hold.owned:
            self.loop.quit()
        return True

    def cancel_hold(self):
        self.wait_end |= self.hold.streaming
        self.hold.end()

    @dbus.service.method(NAME, in_signature="", out_signature="s")
    def Snapshot(self):
        _, info = self.target()
        return json.dumps(dict(nativeGesturesOnly=True, pairingStatus=self.pairing.state, bluez_ok=self.bluez_ok, devices=[dict(id=k, **v) for k, v in self.remotes.items()],
                               canRestartBlueman=bool(blueman.available(self.bus)),
                               canRestoreSource=bool(self.cfg.get("source_restore")), selected=self.address, profile=self.profile, mapping=self.native.describe(), learning=bool(self.learner),
                               learnKey=self.learn_key, learnMessage=self.learn_message,
                               learnRequest=self.learn_request, learnSucceeded=self.learn_succeeded,
                               audio=info, sources=self.input_sources, default=self.source_default,
                               engine=self.engine, session=os.getenv("XDG_SESSION_TYPE", "未知"),
                               armed=bool(self.cfg.get("armed")),
                               autostart=self.autostart,
                               events=list(self.events), audio_running=bool(self.sources)), ensure_ascii=False)

    def mapping(self, op, data):
        if op == "apply":
            self.native.edit(data["key"], data.get("gesture", "single"), data["shortcut"])
        elif op == "layout":
            self.native.select_layout(data["name"], data.get("create", False))
        elif op == "gesture_set":
            self.native.save(data["actions"])
        elif op == "undo":
            if "previousGestures" not in self.profile:
                raise ValueError("当前方案没有可撤销的更改")
            self.native.save(self.profile["previousGestures"])

    def learn(self, key, request=""):
        from .mapping import ALL_KEYS
        if key not in ALL_KEYS:
            raise ValueError("请选择普通键")
        def finish(binding):
            self.learner.close()
            self.learner = None
            self.record_owner = None
            if binding:
                try:
                    if self.native.remote:
                        other = [name for name, origin in self.native.remote.bindings.items()
                                 if name != key and origin == tuple(binding)]
                        if other:
                            raise ValueError("此实体键已属于另一个按钮")
                    self.update_profile(learned={**self.profile.get("learned", {}), key: binding})
                    if self.native.remote:
                        self.native.remote.configure(self.profile["learned"], self.profile.get("gestures", {}))
                    self.learn_succeeded = True
                    self.learn_message = f"已检测到键码 {binding[1]}，现在可以录入快捷键。"
                except Exception as exc:
                    self.learn_message = f"收到按键，但保存或读取映射失败：{exc}"
            else:
                self.learn_message = "未收到可用的蓝牙键码。请确认遥控器已连接；如有多只同型号遥控器，请仅连接要设置的那只。仅通过红外发送的键无法录入。"
            self.report(self.learn_message)
        if not self.native.remote:
            raise ValueError(self.native.describe()["status"])
        self.learner = NativeLearn(finish)
        self.learn_request = request
        self.learn_succeeded = False
        self.learn_key = key
        self.learn_message = ""

    @dbus.service.method(NAME, in_signature="ss", out_signature="s", sender_keyword="sender")
    def Action(self, op, payload, sender=None):
        try:
            data = json.loads(payload)
            if os.environ.get("XDG_SESSION_TYPE") != "x11" and op not in (
                "refresh", "select", "mapping", "pause", "undo_source", "end_record", "denoise", "restart_audio"
            ):
                raise ValueError("当前会话仅支持环境检查和恢复")
            if self.learner and op not in ("refresh", "cancel_learn"):
                raise ValueError("请先完成或取消按键检测")
            if op == "refresh":
                self.refresh()
            elif op == "select":
                if self.cfg.get("source_restore"):
                    raise ValueError("请先恢复默认音源，再切换设备")
                if data["address"] not in self.remotes:
                    raise ValueError("请选择已配对的 Chromecast 遥控器")
                if self.cfg.get("managed_audio") and data["address"] != self.address:
                    unit("stop", "clickdeck-audio.service")
                    self.save(managed_audio=False)
                changed = data["address"] != self.address
                self.save(selected=data["address"])
                if changed:
                    self.cancel_hold()
                    self.native.stop()
                self.learn_key = ""
                self.learn_message = ""
                self.refresh()
            elif op == "denoise":
                if not self.address or data.get("address") != self.address:
                    raise ValueError("所选遥控器已变更，请重新设置降噪")
                enabled, strength = data.get("enabled"), data.get("strength")
                if type(enabled) is not bool or type(strength) is not int or not 0 <= strength <= 100:
                    raise ValueError("请选择有效的降噪开关和 0–100% 的强度")
                self.update_profile(denoise_enabled=enabled, denoise_strength=strength)
            elif op == "record":
                self.record_owner = sender
                self.cancel_hold()
                self.inhibit = time.monotonic() + 60
            elif op == "end_record":
                self.record_owner = None
                self.inhibit = 0
            elif op == "shortcut":
                if not self.address:
                    raise ValueError("请先选择设备")
                keys = chord(data["shortcut"])
                from .keycodes import LINUX_KEYS, x11_code
                if keys[-1] in LINUX_KEYS and not x11_code(keys[-1], lambda _: 0):
                    raise ValueError("此扩展键超出 X11 听写快捷键范围，可用于普通按键映射")
                self.cancel_hold()
                self.update_profile(shortcut=" + ".join(keys), previous=self.profile.get("shortcut", ""))
                self.inhibit = 0
                self.record_owner = None
            elif op == "undo_shortcut":
                self.cancel_hold()
                self.update_profile(shortcut=self.profile.get("previous", ""), previous=self.profile.get("shortcut", ""))
            elif op == "pause":
                self.cancel_hold()
                self.save(armed=False)
            elif op == "resume":
                self.check(focused=False)
                self.save(armed=True)
            elif op == "autostart":
                unit("enable" if data["enabled"] else "disable", UNIT)
            elif op == "source":
                target = self.target()[1].get("source")
                if target not in self.input_sources:
                    raise ValueError("未找到设备音源")
                current = run("pactl", "get-default-source")
                if current != target:
                    self.save(source_restore=self.cfg.get("source_restore") or current, source_target=target)
                    run("pactl", "set-default-source", target)
            elif op == "undo_source":
                previous = self.cfg.get("source_restore")
                if not previous:
                    raise ValueError("没有已保存的旧音源")
                if run("pactl", "get-default-source") == self.cfg.get("source_target"):
                    run("pactl", "set-default-source", previous)
                self.save(source_restore=None, source_target=None)
            elif op in ("mapping", "apply", "undo", "gesture_set", "layout"):
                if not self.address:
                    raise ValueError("请先选择设备")
                if op != "mapping" and os.environ.get("XDG_SESSION_TYPE") != "x11":
                    raise ValueError("此环境仅支持只读检查")
                self.mapping(op, data)
                self.record_owner = None
                self.inhibit = 0
            elif op == "learn":
                self.learn(data["key"], data.get("request", ""))
                self.record_owner = sender
            elif op == "cancel_learn":
                if self.learner:
                    self.learner.close()
                    self.learner = None
                    self.record_owner = None
                    self.learn_message = "已取消检测。"
            elif op == "restart_audio":
                from .audio_health import restart
                if data.get("address", self.address) != self.address:
                    raise ValueError("所选设备已变更，请重新检查")
                self.cancel_hold()
                restart(self.bus, self.address)
                self.report("音频服务已重启，虚拟麦克风已重新连接")
            elif op == "start_audio":
                if self.sources or unit("is-active", "atvvoice", False) == "active":
                    raise ValueError("已有音频服务运行，请检查其设备配置")
                if self.address not in self.remotes:
                    raise ValueError("请先选择设备")
                unit("start", "clickdeck-audio.service")
                self.save(managed_audio=True)
            else:
                raise ValueError("当前状态无法执行此操作")
            self.refresh()
            return ""
        except Exception as exc:
            self.Changed()
            return str(exc)

    def quit_app(self):
        self.shutdown()
        if self.cfg.get("managed_audio"):
            optional("systemctl", "--user", "stop", "--no-block", "clickdeck-audio.service")

    def shutdown(self):
        self.cancel_hold()
        self.ending = True
        return False


def main():
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    name = dbus.service.BusName(NAME, bus, do_not_queue=True)
    loop = GLib.MainLoop()
    service = Bridge(bus, loop)
    from .tray import Tray
    tray = Tray(bus, service.quit_app)
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, service.shutdown)
    try:
        loop.run()
    finally:
        service.pairing.close()
        service.native.stop()
        service.cancel_hold()


if __name__ == "__main__":
    main()
