"""Encrypted SQLite backup and non-overwriting restore."""
import argparse
import os
import sqlite3
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "restore"])
    parser.add_argument("source")
    parser.add_argument("destination")
    args = parser.parse_args()
    key = os.environ.get("GYM_MATE_BACKUP_KEY")
    if not key:
        raise SystemExit("Set a separate GYM_MATE_BACKUP_KEY.")
    cipher = Fernet(key.encode())
    source, target = Path(args.source), Path(args.destination)
    if not source.is_file():
        raise SystemExit("Source does not exist.")
    if args.action == "backup":
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "snapshot.sqlite3"
            with sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True) as src, sqlite3.connect(copy) as dst:
                src.backup(dst)
            data = cipher.encrypt(copy.read_bytes())
    else:
        data = cipher.decrypt(source.read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            check = Path(tmp) / "restore.sqlite3"
            check.write_bytes(data)
            with sqlite3.connect(check) as db:
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise SystemExit("Integrity check failed.")
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
    print("Created", target)


if __name__ == "__main__":
    main()
