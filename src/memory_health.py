"""Privacy-safe diagnostic code for optional document-card retrieval.

Never send exception messages, SQL, file paths, model identifiers or queries to
UI diagnostics. This classification does not explain every underlying cause.
"""
from __future__ import annotations
import sqlite3


def classify_memory_failure(exc: Exception) -> str:
    """Conservative fixed-vocabulary error families, not root cause guesses."""
    if isinstance(exc, (sqlite3.DatabaseError,)) or type(exc).__name__ in {
        'OperationalError', 'IntegrityError', 'DatabaseError', 'ProgrammingError'}:
        return 'database'
    if isinstance(exc, (OSError, TimeoutError)):
        return 'io_timeout'
    if isinstance(exc, (ValueError, OverflowError, ZeroDivisionError)):
        return 'dati_o_dimensioni'
    if isinstance(exc, AttributeError):
        return 'stato_indice'
    if isinstance(exc, (RuntimeError, ImportError, ModuleNotFoundError)):
        return 'runtime_embedding'
    return 'sconosciuto'
