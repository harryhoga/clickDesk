import errno
import socket
import struct
import unittest
from unittest.mock import Mock, patch

from gi.repository import GLib

from clickdeck.pairing import DISCONNECT, ENCRYPTION, KEY_MISSING, LE_LINK, Evidence, PairingMonitor


def packet(event, status, handle=7, extra=0):
    return struct.pack('<BBBBHB', 4, event, 4, status, handle, extra)


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.e = Evidence()
        self.e.handle, self.e.sampled = 7, 1
        self.fail = packet(ENCRYPTION, KEY_MISSING)

    def attempt(self, when):
        self.e.handle, self.e.sampled = 7, when
        self.e.event(self.fail, when)

    def test_only_repeated_independent_attempts(self):
        self.attempt(1)
        self.attempt(1.1)
        self.assertFalse(self.e.missing)
        self.e.event(packet(DISCONNECT, 0), 1.2)
        self.e.event(self.fail, 1.3)  # 旧编号已失效
        self.assertFalse(self.e.missing)
        self.attempt(2)
        self.assertTrue(self.e.missing)
        self.e.event(packet(ENCRYPTION, 0, extra=1), 2.1)
        self.assertFalse(self.e.missing)

    def test_other_devices_timeouts_and_stale_evidence(self):
        for p in [packet(ENCRYPTION, KEY_MISSING, handle=8), packet(ENCRYPTION, 8),
                  packet(DISCONNECT, 0, extra=6), self.fail[:5]]:
            self.e.handle = 7
            self.e.event(p, 1.1)
        self.e.handle = 7
        self.e.event(self.fail, 3)
        self.assertIsNone(self.e.last_failure)
        self.attempt(4)
        self.e.event(packet(DISCONNECT, 0), 5)
        self.attempt(21)
        self.assertFalse(self.e.missing)

    def test_monitor_to_status_and_healthy_recovery(self):
        a, b = socket.socketpair(type=socket.SOCK_DGRAM)
        self.addCleanup(b.close)
        a.setblocking(False)
        changed = Mock()
        m = PairingMonitor(changed)
        self.addCleanup(m.close)
        m.sock = a
        m.peer = bytes(range(6))
        address = '05:04:03:02:01:00'
        m.target = (1, address)
        def kernel(sock, op, req, mutate):
            self.assertEqual(req[:7], m.peer + bytes([LE_LINK]))
            struct.pack_into('=H6sB', req, 8, 7, m.peer, LE_LINK)
        with patch('clickdeck.pairing.fcntl.ioctl', side_effect=kernel):
            m._sample()
            for p in (packet(ENCRYPTION, KEY_MISSING, handle=12), self.fail,
                      packet(DISCONNECT, 0), self.fail):
                b.send(p)
                self.assertTrue(m._read(a.fileno(), GLib.IO_IN))
            self.assertEqual(m.state, 'key_missing')
            changed.assert_called_once()
            m.configure(address, dict(adapter='/org/bluez/hci1', connected=True, resolved=False))
            self.assertEqual(m.state, 'key_missing')
            m.configure(address, dict(adapter='/org/bluez/hci1', connected=True, resolved=True))
            self.assertEqual(m.state, '')
            m.configure('', {})
            self.assertIsNone(m.sock)

    def test_unavailable_and_target_change(self):
        m = PairingMonitor(Mock())
        self.addCleanup(m.close)
        with patch('clickdeck.pairing.socket.socket', side_effect=PermissionError(errno.EPERM, 'denied')) as op:
            for _ in range(2):
                m.configure('00:11:22:33:44:55', dict(adapter='/org/bluez/hci3'))
            self.assertEqual(m.state, 'unavailable')
            self.assertEqual(op.call_count, 1)
            m.configure('', {})
            self.assertEqual(m.state, '')
