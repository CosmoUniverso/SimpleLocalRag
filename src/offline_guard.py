"""Default-deny Python network guard for the offline-only application.

This is a defense-in-depth runtime check, NOT a substitute for an OS firewall:
native executables and third-party compiled extensions run outside Python's
socket methods. No local HTTP listener, cloud endpoint or remote downloads are
features of SimpleLocalRAG.
"""
from __future__ import annotations

import os
import socket

_INSTALLED = False


def _blocked(*args, **kwargs):
    raise PermissionError('SimpleLocalRAG: accesso a rete e socket Internet disabilitato')


def _family_guard(original):
    def guarded(self, *args, **kwargs):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            return _blocked()
        return original(self, *args, **kwargs)
    return guarded


def activate():
    global _INSTALLED
    if _INSTALLED:
        return
    # Transformers/HF must not attempt remote lookup even on a cache miss.
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    os.environ['HF_DATASETS_OFFLINE'] = '1'
    os.environ['DO_NOT_TRACK'] = '1'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    socket.create_connection = _blocked
    for name in ('getaddrinfo','gethostbyname','gethostbyname_ex','gethostbyaddr','getnameinfo'):
        if hasattr(socket,name):
            setattr(socket,name,_blocked)
    for name in ('connect', 'connect_ex', 'bind', 'listen', 'sendto',
                 'send', 'sendall', 'sendmsg', 'recvfrom', 'recvmsg'):
        original = getattr(socket.socket, name, None)
        if original is not None:
            setattr(socket.socket, name, _family_guard(original))
    _INSTALLED = True
