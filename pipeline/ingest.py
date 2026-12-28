"""Load the four CSV files as text and record malformed rows."""
import pathlib

import duckdb

REQUIRED = {
    "patients": {"Id", "BIRTHDATE", "DEATHDATE", "SSN", "DRIVERS", "PASSPORT",
                 "FIRST", "LAST", "ADDRESS"},
    "conditions": {"START", "STOP", "PATIENT", "CODE", "DESCRIPTION"},
    "medications": {"START", "STOP", "PATIENT", "CODE", "DESCRIPTION"},
    "observations": {"DATE", "PATIENT", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"},
}


def load(db: duckdb.DuckDBPyConnection, folder: pathlib.Path) -> None:
    """Create a raw_<name> table per file, plus the shared issues log."""
    db.execute("CREATE TABLE issues (table_name TEXT, line BIGINT, action TEXT, reason TEXT)")
    for name, required in REQUIRED.items():
        path = folder / f"{name}.csv"
        if not path.is_file():
            raise SystemExit(f"Missing file: {path}")
        db.execute(
            f"""CREATE TABLE tmp AS SELECT * FROM read_csv(?, header = true,
                all_varchar = true, delim = ',', quote = '"', store_rejects = true,
                rejects_table = 'bad_{name}', rejects_scan = 'scan_{name}')""",
            [str(path)],
        )
        columns = {row[0] for row in db.execute("DESCRIBE tmp").fetchall()}
        if required - columns:
            raise SystemExit(f"{path.name} is missing columns: {sorted(required - columns)}")
        # Trim stray spaces from every value; a value that is only spaces becomes blank.
        db.execute(f"CREATE TABLE raw_{name} AS SELECT rowid + 2 AS line, "
                   "nullif(trim(COLUMNS(*)), '') FROM tmp")
        db.execute("DROP TABLE tmp")
        # Log the line number and error type only: the raw line holds patient data.
        db.execute(f"""INSERT INTO issues
            SELECT DISTINCT '{name}', line, 'rejected', 'malformed row: ' || error_type
            FROM bad_{name}""")
