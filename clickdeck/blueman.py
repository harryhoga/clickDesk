"""在当前图形会话中重新启动 Blueman 配对助手。"""
import os
import select
import signal
from pathlib import Path

import dbus

NAME = "org.blueman.Applet"


def available(bus):
    return bus.name_has_owner(NAME) and NAME in bus.list_activatable_names()


def restart(bus):
    if not available(bus):
        raise RuntimeError("当前桌面没有可重启的 Blueman 配对助手")
    owner = bus.get_name_owner(NAME)
    broker = dbus.Interface(bus.get_object(dbus.BUS_DAEMON_NAME, dbus.BUS_DAEMON_PATH),
                            dbus.BUS_DAEMON_IFACE)
    pid = int(broker.GetConnectionUnixProcessID(owner))
    # 桌面自启动和用户服务均可能持有这个总线名称。只通知实际持有者退出。
    fd = os.pidfd_open(pid)
    try:
        if (Path(f"/proc/{pid}/comm").read_text().strip() != "blueman-applet"
                or bus.get_name_owner(NAME) != owner):
            raise RuntimeError("配对助手进程已变化，请重新检查")
        wait = select.poll()
        wait.register(fd, select.POLLIN)
        signal.pidfd_send_signal(fd, signal.SIGTERM)
        if not wait.poll(3000):
            raise RuntimeError("Blueman 尚未退出，请稍后重试")
    finally:
        os.close(fd)
    # 即使桌面已自行拉起新实例，总线激活也只会复用该实例。
    broker.StartServiceByName(NAME, dbus.UInt32(0), timeout=6)
    if not bus.name_has_owner(NAME) or bus.get_name_owner(NAME) == owner:
        raise RuntimeError("Blueman 尚未重新启动，请打开系统蓝牙管理器")
