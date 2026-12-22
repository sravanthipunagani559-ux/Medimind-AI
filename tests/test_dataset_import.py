import csv
import sqlite3

import pytest

from backend.dataset_import import (
    CSV_COLUMNS,
    DatasetImportError,
    import_dataset,
)


def write_csv(path, rows, columns=CSV_COLUMNS):
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def sample_row(patient_id="1"):
    return {
        "Patient_ID": patient_id,
        "Age": "44",
        "Gender": "Non-binary",
        "Medical_Condition": "Asthma",
        "Treatment": "Inhaler therapy",
        "Outcome": "Stable",
        "Insurance_Type": "Public",
        "Income": "42000",
        "Region": "North",
        "Smoking_Status": "Non-smoker",
        "Admission_Type": "Elective",
        "Hospital_ID": "321",
        "Length_of_Stay": "3",
    }


def test_import_is_idempotent_and_preserves_unrelated_tables(tmp_path):
    csv_path = tmp_path / "synthetic.csv"
    db_path = tmp_path / "medimind.sqlite3"
    write_csv(csv_path, [sample_row(), sample_row("2")])
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        db.execute("INSERT INTO users VALUES(1,'Existing user')")

    first = import_dataset(csv_path, db_path)
    second = import_dataset(csv_path, db_path)

    assert first.source_rows == 2
    assert first.inserted_rows == 2
    assert first.skipped_existing_rows == 0
    assert second.inserted_rows == 0
    assert second.skipped_existing_rows == 2
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM synthetic_medical_dataset").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM synthetic_dataset_imports").fetchone()[0] == 1
        assert db.execute("SELECT name FROM users WHERE id=1").fetchone()[0] == "Existing user"


def test_conflicting_existing_patient_id_rolls_back_import(tmp_path):
    csv_path = tmp_path / "synthetic.csv"
    db_path = tmp_path / "medimind.sqlite3"
    write_csv(csv_path, [sample_row()])
    import_dataset(csv_path, db_path)

    conflicting_row = sample_row()
    conflicting_row["Treatment"] = "Dietary changes"
    write_csv(csv_path, [conflicting_row, sample_row("2")])

    with pytest.raises(DatasetImportError, match="already exists with different data"):
        import_dataset(csv_path, db_path)

    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM synthetic_medical_dataset").fetchone()[0] == 1
        assert db.execute(
            "SELECT treatment FROM synthetic_medical_dataset WHERE patient_id=1"
        ).fetchone()[0] == "Inhaler therapy"
        assert db.execute("SELECT COUNT(*) FROM synthetic_dataset_imports").fetchone()[0] == 1


def test_import_rejects_duplicate_ids_and_unreviewed_identifier_columns(tmp_path):
    csv_path = tmp_path / "synthetic.csv"
    db_path = tmp_path / "medimind.sqlite3"
    write_csv(csv_path, [sample_row(), sample_row()])
    with pytest.raises(DatasetImportError, match="Duplicate Patient_ID"):
        import_dataset(csv_path, db_path)

    columns = (*CSV_COLUMNS, "Patient_Name")
    row_with_identifier = {**sample_row(), "Patient_Name": "Synthetic Person"}
    write_csv(csv_path, [row_with_identifier], columns)
    with pytest.raises(DatasetImportError, match="headers do not match"):
        import_dataset(csv_path, db_path)

    assert not db_path.exists()
