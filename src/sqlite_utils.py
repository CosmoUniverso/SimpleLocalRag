from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

DatabaseMode = Literal["none", "sqlcipher"]
SQLITE_MAGIC = b"SQLite format 3\x00"
MIN_SQLCIPHER_VERSION = (4, 19, 0)


# The Windows sqlcipher3 0.6.5 wheel reports e.g. "4.20.0 community".
# Accept explicit build editions, not partial, malformed or prerelease versions.
_SQLCIPHER_VERSION_RE = re.compile(
    r"([0-9]+)\.([0-9]+)\.([0-9]+)(?:[ \t]+(?:community|commercial|enterprise))?",
    re.IGNORECASE,
)


def parse_sqlcipher_version(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str):
        raise DatabaseEncryptionUnavailable(f"Versione SQLCipher non riconosciuta: {value!r}")
    match = _SQLCIPHER_VERSION_RE.fullmatch(value.strip())
    if not match:
        raise DatabaseEncryptionUnavailable(f"Versione SQLCipher non riconosciuta: {value!r}")
    return tuple(int(component) for component in match.groups()[:3])

def require_supported_sqlcipher_version(value: str) -> tuple[int, int, int]:
    version = parse_sqlcipher_version(value)
    if version < MIN_SQLCIPHER_VERSION:
        required = ".".join(map(str, MIN_SQLCIPHER_VERSION))
        raise DatabaseEncryptionUnavailable(
            f"SQLCipher {value} è troppo vecchio per la release privacy-first; richiesto >= {required}"
        )
    return version

class DatabaseSecurityError(RuntimeError):
    pass

class DatabaseEncryptionUnavailable(DatabaseSecurityError):
    pass

class DatabaseUnlockError(DatabaseSecurityError):
    pass

class DatabaseMigrationRequired(DatabaseSecurityError):
    pass

class DatabaseFormatError(DatabaseSecurityError):
    pass

@dataclass
class _DatabaseSecurityState:
    mode: DatabaseMode = "none"
    passphrase: str | None = None

_STATE = _DatabaseSecurityState()

def configure_database_security(mode: DatabaseMode = "none", passphrase: str | None = None):
    """Configure database security for this process only.

    Secrets are never persisted by this module. Python strings cannot be reliably zeroized;
    the app therefore drops its reference on exit and documents the RAM-residue limitation.
    """
    if mode not in {"none", "sqlcipher"}:
        raise ValueError(f"Modalità database non supportata: {mode}")
    if mode == "sqlcipher":
        if not isinstance(passphrase, str) or not passphrase:
            raise ValueError("La modalità SQLCipher richiede una passphrase non vuota")
        _STATE.mode = "sqlcipher"
        _STATE.passphrase = passphrase
    else:
        _STATE.mode = "none"
        _STATE.passphrase = None

def clear_database_secret():
    _STATE.passphrase = None
    _STATE.mode = "none"

def get_database_security_mode() -> DatabaseMode:
    return _STATE.mode

def database_file_kind(path) -> str:
    """Return: missing, empty, plaintext, opaque, or memory."""
    path = str(path)
    if path == ":memory:" or path.startswith("file:"):
        return "memory"
    p = Path(path)
    if not p.exists():
        return "missing"
    if p.stat().st_size == 0:
        return "empty"
    try:
        with p.open("rb") as handle:
            header = handle.read(len(SQLITE_MAGIC))
    except OSError as exc:
        raise DatabaseFormatError(f"Impossibile leggere il database: {exc}") from exc
    return "plaintext" if header == SQLITE_MAGIC else "opaque"

def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"

def _load_sqlcipher_dbapi():
    try:
        from sqlcipher3 import dbapi2 as sqlcipher  # type: ignore
    except ImportError as exc:
        raise DatabaseEncryptionUnavailable(
            "SQLCipher richiesto ma il pacchetto sqlcipher3 non è installato"
        ) from exc
    return sqlcipher

def _apply_common_pragmas(conn):
    conn.execute("PRAGMA secure_delete=ON")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA busy_timeout=5000")

def _harden_file_permissions(path):
    path = str(path)
    if path == ":memory:" or path.startswith("file:") or os.name == "nt":
        return
    try:
        Path(path).chmod(0o600)
    except OSError:
        pass

def _connect_sqlcipher(path, *, timeout=5.0):
    passphrase = _STATE.passphrase
    if not passphrase:
        raise DatabaseUnlockError("Passphrase SQLCipher non configurata")
    kind = database_file_kind(path)
    if kind == "plaintext":
        raise DatabaseMigrationRequired(
            "knowledge.db è SQLite plaintext. Migralo a SQLCipher oppure ricrea l'indice cifrato."
        )
    dbapi = _load_sqlcipher_dbapi()
    conn = dbapi.connect(str(path), timeout=timeout)
    try:
        conn.execute(f"PRAGMA key={_sql_literal(passphrase)}")
        version = conn.execute("PRAGMA cipher_version").fetchone()
        if not version or not version[0]:
            raise DatabaseEncryptionUnavailable("Il driver caricato non espone SQLCipher")
        require_supported_sqlcipher_version(str(version[0]))
        status = conn.execute("PRAGMA cipher_status").fetchone()
        if not status or int(status[0]) != 1:
            raise DatabaseEncryptionUnavailable("SQLCipher caricato ma cifratura non attiva sulla connessione")
        conn.execute("PRAGMA cipher_memory_security=ON")
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        _apply_common_pragmas(conn)
    except DatabaseSecurityError:
        conn.close(); raise
    except Exception as exc:
        conn.close()
        raise DatabaseUnlockError(
            "Impossibile sbloccare il database SQLCipher: passphrase errata o database corrotto"
        ) from exc
    _harden_file_permissions(path)
    return conn

def connect_db(path, *, timeout=5.0):
    path = str(path)
    if _STATE.mode == "sqlcipher":
        return _connect_sqlcipher(path, timeout=timeout)
    kind = database_file_kind(path)
    if kind == "opaque":
        raise DatabaseFormatError(
            "Il database non è SQLite plaintext: potrebbe essere cifrato o corrotto. "
            "Abilita database_encryption=sqlcipher se è un database SQLCipher."
        )
    conn = sqlite3.connect(path, timeout=timeout)
    try:
        _apply_common_pragmas(conn)
    except Exception:
        conn.close(); raise
    _harden_file_permissions(path)
    return conn

def verify_sqlcipher_available() -> str:
    dbapi = _load_sqlcipher_dbapi()
    conn = dbapi.connect(":memory:")
    try:
        conn.execute("PRAGMA key='SimpleLocalRag-self-test-not-a-user-secret'")
        row = conn.execute("PRAGMA cipher_version").fetchone()
        if not row or not row[0]:
            raise DatabaseEncryptionUnavailable("PRAGMA cipher_version non disponibile")
        require_supported_sqlcipher_version(str(row[0]))
        status = conn.execute("PRAGMA cipher_status").fetchone()
        if not status or int(status[0]) != 1:
            raise DatabaseEncryptionUnavailable("PRAGMA cipher_status non conferma la cifratura")
        return str(row[0])
    finally:
        conn.close()
