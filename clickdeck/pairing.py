"""只观察所选遥控器的加密结果，不读取按键、音频或配对密钥。"""
import errno
import fcntl
import re
import select
import socket
import struct
import time

from gi.repository import GLib


# Linux HCI 原始套接字；仅订阅断开和加密状态变化两种事件。
DISCONNECT, ENCRYPTION, KEY_MISSING = 0x05, 0x08, 0x06
EVENT_MASK = (1 << DISCONNECT) | (1 << ENCRYPTION)
HCIGETCONNINFO = 0x800448D5
LE_LINK = 0x80


class Evidence:
    def __init__(self):
        self.handle = self.counted = self.last_failure = None
        self.sampled = 0
        self.missing = False

    def event(self, packet, now):
        if len(packet) != 7 or packet[:1] != b'\x04' or packet[2] != 4:
            return
        event, status = packet[1], packet[3]
        handle = int.from_bytes(packet[4:6], 'little')
        if event == DISCONNECT and status == 0:
            if self.handle == handle:
                self.handle = None
            if self.counted == handle:
                self.counted = None
        if event != ENCRYPTION or self.handle != handle or now - self.sampled > 0.35:
            return
        if status == 0 and packet[6]:
            self.clear()
        elif status == KEY_MISSING and self.counted != handle:
            if self.last_failure is not None and now - self.last_failure <= 15:
                self.missing = True
            self.counted = handle
            self.last_failure = now

    def clear(self):
        self.counted = self.last_failure = None
        self.missing = False


class PairingMonitor:
    def __init__(self, changed):
        self.changed = changed
        self.target = None
        self.sock = None
        self.watch = self.timer = 0
        self.retry_at = self.burst_until = 0
        self.evidence = Evidence()

    def close(self):
        for source in (self.watch, self.timer):
            if source:
                GLib.source_remove(source)
        self.watch = self.timer = 0
        if self.sock is not None:
            self.sock.close()
            self.sock = None
        self.evidence = Evidence()
        self.target = None

    def configure(self, address, remote):
        match = re.fullmatch(r'/org/bluez/hci([0-9]+)', remote.get('adapter', ''))
        target = (int(match[1]), address) if match else None
        if self.target != target:
            self.close()
            self.target = target
            self.retry_at = 0
        if not target:
            return
        now = time.monotonic()
        if self.sock is None and now >= self.retry_at:
            try:
                self.peer = bytes.fromhex(address.replace(':', ''))[::-1]
                if len(self.peer) != 6:
                    raise ValueError('蓝牙地址无效')
                self.sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI)
                self.sock.setsockopt(socket.SOL_HCI, socket.HCI_FILTER,
                                     struct.pack('=IIIH2x', 1 << 4, EVENT_MASK, 0, 0))
                self.sock.bind((target[0],))
                mask = self.sock.getsockopt(socket.SOL_HCI, socket.HCI_FILTER, 16)
                if struct.unpack_from('=I', mask, 4)[0] & EVENT_MASK != EVENT_MASK:
                    raise OSError('系统未开放蓝牙加密事件')
                self.sock.setblocking(False)
                self.watch = GLib.io_add_watch(self.sock.fileno(), GLib.PRIORITY_DEFAULT,
                    GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR | GLib.IO_NVAL, self._read)
                self._sample()
            except (OSError, ValueError, AttributeError):
                self._unavailable()
        if (remote.get('connected') and remote.get('resolved')) or (
                self.evidence.last_failure is not None and now - self.evidence.last_failure > 300):
            self.evidence.clear()

    @property
    def state(self):
        if self.target and self.sock is None:
            return 'unavailable'
        return 'key_missing' if self.evidence.missing else ''

    def _unavailable(self):
        target = self.target
        self.close()
        self.target = target
        self.retry_at = time.monotonic() + 30
        self.changed()

    def _sample(self):
        # 查询指定地址当前的 LE 连接。若有未处理的事件，避免把复用的编号归给旧事件。
        req = bytearray(struct.pack('=6sBx', self.peer, LE_LINK) + bytes(16))
        try:
            fcntl.ioctl(self.sock, HCIGETCONNINFO, req, True)
            handle, peer, link = struct.unpack_from('=H6sB', req, 8)
            handle = handle if peer == self.peer and link == LE_LINK else None
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ENOTCONN):
                raise
            handle = None
        if not select.select([self.sock], [], [], 0)[0]:
            self.evidence.handle = handle
            self.evidence.sampled = time.monotonic()

    def _poll(self):
        if time.monotonic() >= self.burst_until:
            self.timer = 0
            return False
        try:
            self._sample()
        except OSError:
            self.timer = 0
            self._unavailable()
            return False
        return True

    def _read(self, fd, condition):
        before = self.state
        try:
            if condition & (GLib.IO_ERR | GLib.IO_NVAL | GLib.IO_HUP):
                raise OSError('蓝牙适配器不可用')
            for _ in range(64):
                try:
                    packet = self.sock.recv(32)
                except BlockingIOError:
                    break
                if not packet:
                    raise OSError('蓝牙适配器已关闭')
                now = time.monotonic()
                self.evidence.event(packet, now)
                # 平时仅等待事件；出现密钥错误后短时采样，提前确认下次重连的编号。
                if packet[:4] == bytes((4, ENCRYPTION, 4, KEY_MISSING)):
                    self.burst_until = now + 15
                    if not self.timer:
                        self.timer = GLib.timeout_add(40, self._poll)
            self._sample()
        except OSError:
            self.watch = 0
            self._unavailable()
            return False
        if before != self.state:
            self.changed()
        return True
