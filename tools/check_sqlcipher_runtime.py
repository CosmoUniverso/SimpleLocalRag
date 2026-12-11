#!/usr/bin/env python3
"""Fail-closed on-disk SQLCipher validation for the provider used in a release."""
from __future__ import annotations

import argparse
import tempfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.sqlite_utils import MIN_SQLCIPHER_VERSION, SQLITE_MAGIC, require_supported_sqlcipher_version


def _q(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--minimum",
        default=".".join(map(str, MIN_SQLCIPHER_VERSION)),
        help="Minimum accepted SQLCipher core version",
    )
    args = parser.parse_args(argv)
    requested = tuple(int(part) for part in args.minimum.split("."))
    if requested != MIN_SQLCIPHER_VERSION:
        raise SystemExit(
            "Il minimum richiesto non coincide con la policy del core: "
            f"{args.minimum} != {'.'.join(map(str, MIN_SQLCIPHER_VERSION))}"
        )
    try:
        from sqlcipher3 import dbapi2 as sqlcipher  # type: ignore
    except ImportError as exc:
        raise SystemExit("FAIL: sqlcipher3 non installato") from exc

    key = "SimpleLocalRag-release-self-test-on-disk"
    with tempfile.TemporaryDirectory(prefix="slr-sqlcipher-") as tmp:
        db = Path(tmp) / "probe.db"
        conn = sqlcipher.connect(str(db))
        try:
            conn.execute(f"PRAGMA key={_q(key)}")
            version_row = conn.execute("PRAGMA cipher_version").fetchone()
            status = conn.execute("PRAGMA cipher_status").fetchone()
            if not version_row or not version_row[0]:
                raise SystemExit("FAIL: PRAGMA cipher_version non disponibile")
            require_supported_sqlcipher_version(str(version_row[0]))
            if not status or int(status[0]) != 1:
                raise SystemExit("FAIL: PRAGMA cipher_status != 1")
            conn.execute("PRAGMA cipher_memory_security=ON")
            conn.execute("CREATE TABLE encryption_probe(value TEXT NOT NULL)")
            conn.execute("INSERT INTO encryption_probe VALUES('ok')")
            conn.commit()
        finally:
            conn.close()

        header = db.read_bytes()[: len(SQLITE_MAGIC)]
        if header == SQLITE_MAGIC:
            raise SystemExit("FAIL: il database su disco espone l'header SQLite plaintext")

        verify = sqlcipher.connect(str(db))
        try:
            verify.execute(f"PRAGMA key={_q(key)}")
            status = verify.execute("PRAGMA cipher_status").fetchone()
            if not status or int(status[0]) != 1:
                raise SystemExit("FAIL: cipher_status non attivo alla riapertura")
            row = verify.execute("SELECT value FROM encryption_probe").fetchone()
            if row != ("ok",):
                raise SystemExit("FAIL: round-trip SQLCipher su disco")
            integrity = verify.execute("PRAGMA cipher_integrity_check").fetchall()
            if integrity:
                raise SystemExit(f"FAIL: cipher_integrity_check: {integrity}")
        finally:
            verify.close()

        wrong = sqlcipher.connect(str(db))
        wrong_accepted = False
        try:
            wrong.execute("PRAGMA key='definitely-wrong-key'")
            try:
                wrong.execute("SELECT count(*) FROM sqlite_master").fetchone()
                wrong_accepted = True
            except Exception:
                pass
        finally:
            wrong.close()
        if wrong_accepted:
            raise SystemExit("FAIL: il database è leggibile con una chiave errata")

    print(f"SQLCIPHER RUNTIME: PASS — {version_row[0]} on-disk (minimum {args.minimum})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
