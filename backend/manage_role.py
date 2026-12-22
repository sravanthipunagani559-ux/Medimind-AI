"""Change a MediMind account role from the local server console."""
from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DEFAULT_DB_PATH = Path(os.getenv("DATABASE_PATH", str(ROOT / "instance" / "medimind.sqlite3")))
ALLOWED_ROLES = ("patient", "analyst", "admin")


def set_user_role(username: str, role: str, db_path: Path = DEFAULT_DB_PATH) -> str:
    normalized_username = username.strip()
    if not normalized_username or role not in ALLOWED_ROLES:
        raise ValueError("Provide a username and one of the supported roles.")

    connection = sqlite3.connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        user = connection.execute(
            "SELECT id,role FROM users WHERE username=? COLLATE NOCASE",
            (normalized_username,),
        ).fetchone()
        if not user:
            raise ValueError("No account matches that username.")
        connection.execute("UPDATE users SET role=? WHERE id=?", (role, user[0]))
        connection.commit()
        return role
    except (sqlite3.Error, ValueError):
        connection.rollback()
        raise
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Set a MediMind account role using local database access.")
    parser.add_argument("username", help="Existing account username")
    parser.add_argument("role", choices=ALLOWED_ROLES)
    parser.add_argument("--database", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()
    try:
        role = set_user_role(args.username, args.role, args.database)
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.error(str(error))
    print(f"Account role updated to {role}.")


if __name__ == "__main__":
    main()
