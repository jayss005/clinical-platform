"""Summarise data problems without printing names, IDs or other patient details.

Usage: python tools/profile_data.py <data-folder>
"""
import pathlib
import sys

import duckdb

TABLES = ["patients", "conditions", "medications", "observations"]
DATE_COLUMNS = {
    "patients": ["BIRTHDATE", "DEATHDATE"],
    "conditions": ["START", "STOP"],
    "medications": ["START", "STOP"],
    "observations": ["DATE"],
}


def load(folder: pathlib.Path) -> duckdb.DuckDBPyConnection:
    db = duckdb.connect()
    for name in TABLES:
        path = folder / f"{name}.csv"
        if not path.is_file():
            sys.exit(f"Missing file: {path}")
        db.read_csv(str(path), header=True, all_varchar=True).create(name)
    return db


def count(db, sql: str) -> int:
    return db.execute(sql).fetchone()[0]


def show(db, title: str, sql: str) -> None:
    print(f"  {title}:")
    rows = db.execute(sql).fetchall()
    for row in rows:
        print("   ", " | ".join("(blank)" if v is None else str(v) for v in row))
    if not rows:
        print("    none")


def profile_table(db, table: str) -> None:
    columns = [row[0] for row in db.execute(f"DESCRIBE {table}").fetchall()]
    total = count(db, f"SELECT count(*) FROM {table}")
    distinct = count(db, f"SELECT count(*) FROM (SELECT DISTINCT * FROM {table})")
    print(f"\n=== {table}: {total} rows, {total - distinct} exact repeats ===")
    print("  columns:", ", ".join(columns))

    blanks = {c: count(db, f'SELECT count(*) - count("{c}") FROM {table}') for c in columns}
    print("  blanks:", {c: n for c, n in blanks.items() if n})

    for col in DATE_COLUMNS[table]:
        show(db, f"{col} formats", f"""
            SELECT regexp_replace("{col}", '[0-9]', '9', 'g') AS shape, count(*)
            FROM {table} GROUP BY shape ORDER BY count(*) DESC LIMIT 6""")
        bad = count(db, f"""
            SELECT count(*) FROM {table}
            WHERE "{col}" IS NOT NULL AND TRY_CAST(substr("{col}", 1, 10) AS DATE) IS NULL""")
        future = count(db, f"""
            SELECT count(*) FROM {table}
            WHERE TRY_CAST(substr("{col}", 1, 10) AS DATE) > current_date""")
        print(f"  {col}: {bad} unreadable, {future} in the future")

    if table != "patients":
        unknown = count(db, f"""
            SELECT count(*) FROM {table} t
            WHERE NOT EXISTS (SELECT 1 FROM patients p WHERE p.Id = t.PATIENT)""")
        print(f"  rows with unknown patient: {unknown}")

    if "STOP" in columns:
        reversed_rows = count(db, f"""
            SELECT count(*) FROM {table}
            WHERE TRY_CAST(substr(STOP, 1, 10) AS DATE)
                < TRY_CAST(substr(START, 1, 10) AS DATE)""")
        print(f"  STOP before START: {reversed_rows}")


def profile_question(db) -> None:
    print("\n=== Things that affect the research question ===")
    repeated_ids = count(db, "SELECT count(*) - count(DISTINCT Id) FROM patients")
    print(f"  repeated or blank patient Ids: {repeated_ids}")
    show(db, "metformin drug names", """
        SELECT DESCRIPTION, CODE, count(*) FROM medications
        WHERE lower(DESCRIPTION) LIKE '%metformin%'
        GROUP BY DESCRIPTION, CODE ORDER BY count(*) DESC""")
    show(db, "HbA1c units (unit, rows, non-numeric, min, max)", """
        SELECT UNITS, count(*), count(*) FILTER (WHERE TRY_CAST(VALUE AS DOUBLE) IS NULL),
               min(TRY_CAST(VALUE AS DOUBLE)), max(TRY_CAST(VALUE AS DOUBLE))
        FROM observations WHERE CODE = '4548-4' GROUP BY UNITS""")
    show(db, "lab codes with more than one unit", """
        SELECT CODE, string_agg(DISTINCT coalesce(UNITS, '(blank)'), ', ')
        FROM observations GROUP BY CODE
        HAVING count(DISTINCT coalesce(UNITS, '(blank)')) > 1 ORDER BY CODE""")


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    db = load(pathlib.Path(sys.argv[1]))
    for table in TABLES:
        profile_table(db, table)
    profile_question(db)


if __name__ == "__main__":
    main()