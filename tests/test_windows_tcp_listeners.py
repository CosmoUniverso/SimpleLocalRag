import ctypes
import struct
import unittest
from unittest.mock import patch

from src import windows_tcp_listeners as tcp


class WindowsTcpListenersTests(unittest.TestCase):
    def test_decodes_both_families_owner_pid_and_network_order_ports(self):
        ipv4 = struct.pack('<I4s4s4sII', 2, b'\x7f\0\0\x01', b'\x1f\xa3\xff\xff',
                           bytes(4), 0, 42)
        ipv6 = struct.pack('<16s4s4s16sIIII', bytes(16), bytes(4), b'\x1f\x90\0\0',
                           bytes(16), 0, 0, 2, 43)

        def table(buffer, size, _order, family, _cls, _reserved):
            payload = struct.pack('<I', 1) + (ipv4 if family == tcp._AF_INET else ipv6)
            ctypes.memmove(buffer, payload, len(payload))
            ctypes.cast(size, ctypes.POINTER(ctypes.c_uint32)).contents.value = len(payload)
            return 0

        with patch.object(tcp, '_read_table', return_value=table):
            self.assertEqual(tcp.listener_snapshot({8099, 8080}),
                             {(8099, 42, '127.0.0.1'), (8080, 43, '::')})

    def test_retries_table_growth_and_rejects_truncated_snapshot(self):
        capacities = []

        def table(buffer, size, _order, _family, _cls, _reserved):
            length = ctypes.cast(size, ctypes.POINTER(ctypes.c_uint32)).contents
            capacities.append(length.value)
            if len(capacities) == 1:
                length.value = 8192
                return 122
            ctypes.memmove(buffer, struct.pack('<I', 1), 4)
            length.value = 4
            return 0

        with patch.object(tcp, '_read_table', return_value=table):
            with self.assertRaises(OSError):
                tcp.listener_snapshot({8099})
        self.assertEqual(capacities, [4096, 8192])
