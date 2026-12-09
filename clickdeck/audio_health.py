"""仅对所选音频进程提供可确认的恢复操作。"""
import time
from .platform import audio, devices, run, unit


def owning_unit(pid):
    for name in ("atvvoice.service", "clickdeck-audio.service"):
        actual = run("systemctl", "--user", "show", name, "-p", "MainPID", "--value", check=False)
        if pid and actual == str(pid):
            return name
    return ""


def restart(bus, address):
    instances = audio(bus)
    matches = [item for item in instances.values() if item["address"] == address]
    if len(matches) != 1:
        raise ValueError("无法唯一定位所选设备的音频服务")
    old = matches[0]
    if old["state"] != "connected" and not (
            old["state"] == "disconnected" and devices().get(address, {}).get("connected")):
        raise ValueError("请连接遥控器并松开助理键后重试")
    service = owning_unit(old["pid"])
    if not service:
        raise ValueError("此音频进程未由已识别的用户服务管理")
    restore_default = run("pactl", "get-default-source") == old["source"]
    unit("restart", service)
    for _ in range(35):
        for item in audio(bus).values():
            if (item["address"] != address or item["pid"] == old["pid"]
                    or item["state"] != "connected"):
                continue
            names = {line.split("\t")[1] for line in run("pactl", "list", "short", "sources").splitlines()
                     if "\t" in line}
            if item["source"] not in names:
                continue
            if restore_default and run("pactl", "get-default-source") != item["source"]:
                run("pactl", "set-default-source", item["source"])
            return
        time.sleep(.2)
    raise RuntimeError("已发起重启，虚拟源尚未就绪。重新连接后请核对默认麦克风")
