import argparse
import os
import shutil
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="ClickDeck · 咔嗒")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--daemon", action="store_true", help="启动后台事件桥")
    mode.add_argument("--audio", action="store_true", help="为所选设备启动 Rust 音频服务")
    mode.add_argument("--status", action="store_true", help="只读检查环境")
    mode.add_argument("--recover", action="store_true", help="清理服务退出时的持键")
    args = parser.parse_args()
    if args.recover:
        from .recovery import recover_keys
        return recover_keys()
    if args.daemon:
        from .daemon import main as serve
        serve()
    elif args.audio:
        from .core import config_dir, read
        import dbus
        from .platform import devices, audio
        if audio(dbus.SessionBus()):
            parser.exit(1, "已有 ATVVoice 实例运行，请直接选择其音源。\n")
        settings = config_dir() / "config.json"
        config = read(settings, {})
        address = config.get("selected")
        if address not in devices():
            parser.exit(1, "请先在设备页选择已配对的遥控器\n")
        local = Path(__file__).resolve().parents[1] / "bin/clickdeck-audio"
        binary = str(local) if local.is_file() else shutil.which("clickdeck-audio")
        if not binary:
            parser.exit(1, "请先构建或安装 clickdeck-audio\n")
        # 仅对此机型随附的 v0.2.0 修正版使用已验证的超时兼容参数。
        os.execv(binary, [binary, "-d", address, "--frame-timeout", "0", "--settings", str(settings)])
    elif args.status:
        import dbus
        from .platform import devices, audio, current_engine, unit, UNIT
        try:
            print("已配对的 Chromecast 遥控器", len(devices()))
        except (OSError, dbus.DBusException):
            print("蓝牙服务不可用")
        try:
            bus = dbus.SessionBus()
            print("ATVVoice 实例", len(audio(bus)))
            print("当前输入法", current_engine(bus) or "未知")
        except dbus.DBusException:
            print("用户会话总线不可用")
        print("咔嗒后台状态", unit("is-active", UNIT, False))
    else:
        from .gui import main as window
        return window()


if __name__ == "__main__":
    sys.exit(main())
