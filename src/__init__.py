"""Offline-only core. Reject Python Internet socket use before app imports."""
from .offline_guard import activate as _activate
_activate()
