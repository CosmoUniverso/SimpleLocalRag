from __future__ import annotations
from src.sqlite_utils import configure_database_security, database_file_kind
MIN_NEW_PASSPHRASE_CHARS = 12

def needs_new_database_confirmation(db_path) -> bool:
    return database_file_kind(db_path) in {"missing", "empty"}

def validate_new_database_passphrase(passphrase: str, confirmation: str):
    if len(passphrase) < MIN_NEW_PASSPHRASE_CHARS:
        raise ValueError(f"La passphrase del nuovo database deve avere almeno {MIN_NEW_PASSPHRASE_CHARS} caratteri")
    if passphrase != confirmation:
        raise ValueError("Le due passphrase non coincidono")

def configure_startup_database(mode: str, db_path, passphrase: str | None = None, confirmation: str | None = None):
    if mode == "none":
        configure_database_security("none"); return
    if mode != "sqlcipher": raise ValueError(f"Modalità database non supportata: {mode}")
    if not passphrase: raise ValueError("Passphrase SQLCipher mancante")
    if needs_new_database_confirmation(db_path):
        validate_new_database_passphrase(passphrase, confirmation or "")
    configure_database_security("sqlcipher", passphrase)
