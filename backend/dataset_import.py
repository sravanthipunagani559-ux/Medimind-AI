"""Validated, idempotent import for the reviewed medical dataset."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DEFAULT_CSV_PATH = ROOT / "Datasets" / "medical_data.csv"
DEFAULT_DB_PATH = Path(os.getenv("DATABASE_PATH", str(ROOT / "instance" / "medimind.sqlite3")))

CSV_COLUMNS = (
    "Patient_ID",
    "Age",
    "Gender",
    "Medical_Condition",
    "Treatment",
    "Outcome",
    "Insurance_Type",
    "Income",
    "Region",
    "Smoking_Status",
    "Admission_Type",
    "Hospital_ID",
    "Length_of_Stay",
)
DATABASE_COLUMNS = (
    "patient_id",
    "age",
    "gender",
    "medical_condition",
    "treatment",
    "outcome",
    "insurance_type",
    "income",
    "region",
    "smoking_status",
    "admission_type",
    "hospital_id",
    "length_of_stay",
)


class DatasetImportError(ValueError):
    """Raised when a source CSV fails validation or conflicts with stored data."""


@dataclass(frozen=True)
class ImportResult:
    source_name: str
    source_sha256: str
    source_rows: int
    inserted_rows: int
    skipped_existing_rows: int


def _read_csv(csv_path: Path) -> tuple[list[dict[str, object]], str]:
    if not csv_path.is_file():
        raise DatasetImportError(f"CSV file not found: {csv_path}")

    try:
        raw_bytes = csv_path.read_bytes()
    except OSError as error:
        raise DatasetImportError(f"Could not read CSV file: {csv_path}") from error
    source_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise DatasetImportError("CSV must be encoded as UTF-8.") from error

    reader = csv.DictReader(io.StringIO(text, newline=""))
    headers = reader.fieldnames or []
    if len(headers) != len(set(headers)) or set(headers) != set(CSV_COLUMNS):
        raise DatasetImportError("CSV headers do not match the reviewed dataset schema.")

    parsed_rows: list[dict[str, object]] = []
    seen_ids: set[int] = set()
    for line_number, row in enumerate(reader, start=2):
        if None in row or any(row.get(column) is None for column in CSV_COLUMNS):
            raise DatasetImportError(f"Malformed CSV row at line {line_number}.")

        values = {column: (row[column] or "").strip() for column in CSV_COLUMNS}
        if any(not value or "\x00" in value or len(value) > 200 for value in values.values()):
            raise DatasetImportError(f"Empty or invalid value at CSV line {line_number}.")

        try:
            parsed = {
                "patient_id": int(values["Patient_ID"]),
                "age": int(values["Age"]),
                "income": int(values["Income"]),
                "hospital_id": int(values["Hospital_ID"]),
                "length_of_stay": int(values["Length_of_Stay"]),
                "gender": values["Gender"],
                "medical_condition": values["Medical_Condition"],
                "treatment": values["Treatment"],
                "outcome": values["Outcome"],
                "insurance_type": values["Insurance_Type"],
                "region": values["Region"],
                "smoking_status": values["Smoking_Status"],
                "admission_type": values["Admission_Type"],
            }
        except ValueError as error:
            raise DatasetImportError(f"Invalid numeric value at CSV line {line_number}.") from error

        if parsed["patient_id"] < 1:
            raise DatasetImportError(f"Patient_ID must be positive at CSV line {line_number}.")
        if not 0 <= parsed["age"] <= 120:
            raise DatasetImportError(f"Age is out of range at CSV line {line_number}.")
        if parsed["income"] < 0 or parsed["hospital_id"] < 1 or parsed["length_of_stay"] < 0:
            raise DatasetImportError(f"Numeric value is out of range at CSV line {line_number}.")
        if parsed["patient_id"] in seen_ids:
            raise DatasetImportError(f"Duplicate Patient_ID at CSV line {line_number}.")

        seen_ids.add(parsed["patient_id"])
        parsed_rows.append(parsed)

    if not parsed_rows:
        raise DatasetImportError("CSV contains no patient records.")
    return parsed_rows, source_sha256


def import_dataset(
    csv_path: Path = DEFAULT_CSV_PATH,
    db_path: Path = DEFAULT_DB_PATH,
) -> ImportResult:
    csv_path = Path(csv_path)
    db_path = Path(db_path)
    rows, source_sha256 = _read_csv(csv_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    columns = DATABASE_COLUMNS
    placeholders = ",".join("?" for _ in columns)
    connection = sqlite3.connect(db_path, isolation_level=None)
    connection.row_factory = sqlite3.Row
    inserted = 0
    skipped = 0
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS synthetic_medical_dataset (
              patient_id INTEGER PRIMARY KEY CHECK(patient_id > 0),
              age INTEGER NOT NULL CHECK(age BETWEEN 0 AND 120),
              gender TEXT NOT NULL,
              medical_condition TEXT NOT NULL,
              treatment TEXT NOT NULL,
              outcome TEXT NOT NULL,
              insurance_type TEXT NOT NULL,
              income INTEGER NOT NULL CHECK(income >= 0),
              region TEXT NOT NULL,
              smoking_status TEXT NOT NULL,
              admission_type TEXT NOT NULL,
              hospital_id INTEGER NOT NULL CHECK(hospital_id > 0),
              length_of_stay INTEGER NOT NULL CHECK(length_of_stay >= 0)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS synthetic_dataset_imports (
              id INTEGER PRIMARY KEY,
              source_name TEXT NOT NULL,
              source_sha256 TEXT NOT NULL,
              source_rows INTEGER NOT NULL,
              inserted_rows INTEGER NOT NULL,
              skipped_existing_rows INTEGER NOT NULL,
              imported_at TEXT NOT NULL,
              UNIQUE(source_name, source_sha256)
            )
        """)

        for row in rows:
            patient_id = row["patient_id"]
            existing = connection.execute(
                "SELECT * FROM synthetic_medical_dataset WHERE patient_id=?",
                (patient_id,),
            ).fetchone()
            values = tuple(row[column] for column in columns)
            if existing is not None:
                stored_values = tuple(existing[column] for column in columns)
                if stored_values != values:
                    raise DatasetImportError(
                        f"Patient_ID {patient_id} already exists with different data; "
                        "the import was rolled back."
                    )
                skipped += 1
                continue
            connection.execute(
                f"INSERT INTO synthetic_medical_dataset ({','.join(columns)}) "
                f"VALUES ({placeholders})",
                values,
            )
            inserted += 1

        connection.execute(
            "INSERT OR IGNORE INTO synthetic_dataset_imports "
            "(source_name,source_sha256,source_rows,inserted_rows,skipped_existing_rows,imported_at) "
            "VALUES (?,?,?,?,?,?)",
            (
                csv_path.name,
                source_sha256,
                len(rows),
                inserted,
                skipped,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )
        connection.commit()
    except (sqlite3.Error, DatasetImportError):
        connection.rollback()
        raise
    finally:
        connection.close()

    return ImportResult(csv_path.name, source_sha256, len(rows), inserted, skipped)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import the reviewed medical CSV into SQLite.")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV_PATH, help="CSV file to import")
    parser.add_argument("--database", type=Path, default=DEFAULT_DB_PATH, help="SQLite database path")
    args = parser.parse_args()
    try:
        result = import_dataset(args.csv, args.database)
    except (DatasetImportError, sqlite3.Error, OSError) as error:
        parser.error(str(error))
    print(json.dumps(asdict(result), indent=2))


if __name__ == "__main__":
    main()
