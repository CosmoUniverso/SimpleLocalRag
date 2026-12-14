"""Local Windows TCP listener ownership snapshots from IP Helper."""

import ctypes
from functools import lru_cache
from ipaddress import ip_address


_DWORD = ctypes.c_uint32
_ADDRESS4 = ctypes.c_ubyte * 4
_ADDRESS6 = ctypes.c_ubyte * 16
_AF_INET = 2
_AF_INET6 = 23  # Windows SDK address family values
_OWNER_PID_LISTENER = 3  # TCP_TABLE_OWNER_PID_LISTENER
_INSUFFICIENT_BUFFER = 122
_LISTEN = 2
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x800


class _Tcp4Row(ctypes.Structure):
    _fields_ = [
        ('state', _DWORD),
        ('address', _ADDRESS4),
        ('port', _ADDRESS4),
        ('remote_address', _ADDRESS4),
        ('remote_port', _DWORD),
        ('pid', _DWORD),
    ]


class _Tcp6Row(ctypes.Structure):
    _fields_ = [
        ('address', _ADDRESS6),
        ('scope_id', _ADDRESS4),
        ('port', _ADDRESS4),
        ('remote_address', _ADDRESS6),
        ('remote_scope_id', _DWORD),
        ('remote_port', _DWORD),
        ('state', _DWORD),
        ('pid', _DWORD),
    ]


@lru_cache(maxsize=1)
def _read_table():
    # Resolve the system DLL once. Each lookup below still reads the live table.
    get_table = ctypes.WinDLL('iphlpapi.dll', winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32).GetExtendedTcpTable
    get_table.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DWORD), ctypes.c_int,
                          _DWORD, ctypes.c_int, _DWORD]
    get_table.restype = _DWORD
    return get_table


def _rows(family, row_type):
    get_table = _read_table()
    size = _DWORD(4096)
    header_size = ctypes.sizeof(_DWORD)
    for _ in range(4):
        if not header_size <= size.value <= 16 * 1024 * 1024:
            break
        buffer = ctypes.create_string_buffer(size.value)
        status = get_table(buffer, ctypes.byref(size), False, family, _OWNER_PID_LISTENER, 0)
        if status == _INSUFFICIENT_BUFFER:
            continue
        if status:
            raise OSError(status, 'Windows TCP listener snapshot failed')
        count = _DWORD.from_buffer(buffer).value
        end = header_size + count * ctypes.sizeof(row_type)
        if end > min(size.value, len(buffer)):
            break
        return (row_type * count).from_buffer(buffer, header_size)
    raise OSError('Invalid or unstable Windows TCP listener table')


def listener_snapshot(ports):
    """Return port, PID and address for every matching IPv4 or IPv6 listener."""
    snapshot = set()
    for family, row_type in ((_AF_INET, _Tcp4Row), (_AF_INET6, _Tcp6Row)):
        for row in _rows(family, row_type):
            if row.state != _LISTEN:
                raise OSError('Unexpected state in Windows TCP listener table')
            port = int.from_bytes(bytes(row.port[:2]), 'big')
            if port in ports:
                address = str(ip_address(bytes(row.address)))
                if family == _AF_INET6 and (scope := int.from_bytes(bytes(row.scope_id), 'big')):
                    address = f'{address}%{scope}'
                snapshot.add((port, row.pid, address))
    return snapshot
