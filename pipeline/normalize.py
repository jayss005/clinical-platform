"""Clean the raw tables. Every removed, rejected or changed row is logged."""
import pathlib

import duckdb

DRUG_MAP = pathlib.Path(__file__).with_name("drug_map.csv")
EVENT_TABLES = ["conditions", "medications", "observations"]
# code -> (standard unit, other accepted spellings of it)
UNIT_RULES = {
    "4548-4": ("%", []),
    "10834-0": ("g/dL", []),
    "1742-6": ("U/L", ["[iU]/L"]),
    "1920-8": ("U/L", ["[iU]/L"]),
    "6768-6": ("U/L", ["[iU]/L"]),
    "33914-3": ("mL/min/{1.73_m2}", ["mL/min"]),
}


def parse_date(column: str) -> str:
    """SQL for the calendar date as written, or NULL if it is not a valid date."""
    return (f"CASE WHEN regexp_matches({column}, '^\\d{{4}}-\\d{{2}}-\\d{{2}}($|T| )') "
            f"THEN TRY_CAST(substr({column}, 1, 10) AS DATE) END")


def drop_rows(db, table: str, source: str, condition: str, reason: str,
              action: str = "rejected") -> None:
    """Log the rows matching a condition, then delete them."""
    db.execute(f"INSERT INTO issues SELECT '{table}', line, '{action}', '{reason}' "
               f"FROM {source} WHERE {condition}")
    db.execute(f"DELETE FROM {source} WHERE {condition}")


def note_rows(db, table: str, source: str, condition: str, reason: str) -> None:
    """Log rows that are kept but changed."""
    db.execute(f"INSERT INTO issues SELECT '{table}', line, 'changed', '{reason}' "
               f"FROM {source} WHERE {condition}")


def remove_repeats(db, table: str) -> None:
    columns = [row[0] for row in db.execute(f"DESCRIBE raw_{table}").fetchall()]
    keys = ", ".join(f'"{c}"' for c in columns if c != "line")
    repeats = (f"line IN (SELECT line FROM raw_{table} QUALIFY "
               f"row_number() OVER (PARTITION BY {keys} ORDER BY line) > 1)")
    drop_rows(db, table, f"raw_{table}", repeats, "exact repeat", "removed")


def clean_patients(db) -> None:
    remove_repeats(db, "patients")
    db.execute(f"""CREATE TABLE patients AS SELECT line, Id AS patient,
        {parse_date('BIRTHDATE')} AS birth_date, {parse_date('DEATHDATE')} AS death_date,
        DEATHDATE AS death_text FROM raw_patients""")
    drop_rows(db, "patients", "patients", "patient IS NULL", "blank patient id")
    drop_rows(db, "patients", "patients",
              "patient IN (SELECT patient FROM patients GROUP BY patient HAVING count(*) > 1)",
              "conflicting rows share a patient id")
    drop_rows(db, "patients", "patients",
              "birth_date IS NULL OR birth_date > current_date", "impossible birth date")
    bad_death = ("death_text IS NOT NULL AND (death_date IS NULL "
                 "OR death_date < birth_date OR death_date > current_date)")
    note_rows(db, "patients", "patients", bad_death, "impossible death date blanked")
    db.execute(f"UPDATE patients SET death_date = NULL WHERE {bad_death}")


def check_events(db, table: str, date_column: str) -> None:
    """Rules shared by conditions, medications and observations."""
    remove_repeats(db, table)
    db.execute(f"""CREATE TABLE {table} AS
        SELECT r.*, {parse_date(f'r."{date_column}"')} AS event_date, p.birth_date
        FROM raw_{table} r LEFT JOIN patients p ON p.patient = r.PATIENT""")
    drop_rows(db, table, table, "birth_date IS NULL", "unknown or rejected patient")
    drop_rows(db, table, table, "event_date IS NULL OR event_date > current_date",
              "impossible date")
    drop_rows(db, table, table, "event_date < birth_date", "dated before birth")
    drop_rows(db, table, table, "CODE IS NULL", "blank code")


def fix_stop_dates(db, table: str) -> None:
    db.execute(f"ALTER TABLE {table} ADD COLUMN stop_date DATE")
    db.execute(f"UPDATE {table} SET stop_date = {parse_date('STOP')}")
    bad = "STOP IS NOT NULL AND (stop_date IS NULL OR stop_date < event_date)"
    note_rows(db, table, table, bad, "impossible STOP date blanked")
    db.execute(f"UPDATE {table} SET stop_date = NULL WHERE {bad}")


def add_generic_names(db) -> None:
    db.execute("CREATE TABLE drug_map AS SELECT * FROM read_csv(?, header = true, "
               "all_varchar = true)", [str(DRUG_MAP)])
    note_rows(db, "medications", "medications",
              "CODE NOT IN (SELECT code FROM drug_map)",
              "drug code not in map, description used as name")
    db.execute("""CREATE TABLE medications_named AS
        SELECT m.*, coalesce(d.generic_name, lower(m.DESCRIPTION), 'unknown') AS generic_name
        FROM medications m LEFT JOIN drug_map d ON d.code = m.CODE""")
    db.execute("DROP TABLE medications")
    db.execute("ALTER TABLE medications_named RENAME TO medications")


def normalize_labs(db) -> None:
    table = "observations"
    drop_rows(db, table, table, "VALUE IS NULL", "blank value")
    db.execute("ALTER TABLE observations ADD COLUMN value_num DOUBLE")
    db.execute("UPDATE observations SET value_num = TRY_CAST(VALUE AS DOUBLE) "
               "WHERE lower(TYPE) = 'numeric'")
    drop_rows(db, table, table,
              "lower(TYPE) = 'numeric' AND (value_num IS NULL OR NOT isfinite(value_num))",
              "numeric result is not a number")

    # Globulin: values under 10 labelled g/L are really g/dL (2.7 g/L is implausible).
    mislabelled = "CODE = '10834-0' AND UNITS = 'g/L' AND value_num < 10"
    note_rows(db, table, table, mislabelled, "wrong g/L label corrected to g/dL")
    db.execute(f"UPDATE observations SET UNITS = 'g/dL' WHERE {mislabelled}")
    true_grams = "CODE = '10834-0' AND UNITS = 'g/L'"
    note_rows(db, table, table, true_grams, "converted g/L to g/dL")
    db.execute(f"UPDATE observations SET value_num = value_num / 10, UNITS = 'g/dL' "
               f"WHERE {true_grams}")

    # HbA1c in mmol/mol (IFCC) to % (NGSP), rounded to the one decimal HbA1c is reported in.
    ifcc = "CODE = '4548-4' AND UNITS = 'mmol/mol' AND value_num IS NOT NULL"
    note_rows(db, table, table, ifcc, "converted HbA1c mmol/mol to %")
    db.execute(f"UPDATE observations SET value_num = round(value_num / 10.929 + 2.15, 1), "
               f"UNITS = '%' WHERE {ifcc}")

    for code, (unit, aliases) in UNIT_RULES.items():
        for alias in aliases:
            match = f"CODE = '{code}' AND UNITS = '{alias}'"
            note_rows(db, table, table, match, f"unit {alias} renamed to {unit}")
            db.execute(f"UPDATE observations SET UNITS = '{unit}' WHERE {match}")

    # One unit per test: the fixed rule, otherwise the most common unit in this folder.
    db.execute("""CREATE TABLE standard_units AS
        SELECT CODE AS code, mode(UNITS) AS unit FROM observations
        WHERE lower(TYPE) = 'numeric' GROUP BY CODE""")
    for code, (unit, _) in UNIT_RULES.items():
        db.execute("UPDATE standard_units SET unit = ? WHERE code = ?", [unit, code])
    drop_rows(db, table, table,
              "lower(TYPE) = 'numeric' AND EXISTS (SELECT 1 FROM standard_units s "
              "WHERE s.code = observations.CODE "
              "AND s.unit IS DISTINCT FROM observations.UNITS)",
              "wrong or missing unit")
    drop_rows(db, table, table,
              "CODE = '4548-4' AND (value_num IS NULL OR value_num NOT BETWEEN 2 AND 25)",
              "implausible HbA1c")


def normalize(db: duckdb.DuckDBPyConnection) -> None:
    clean_patients(db)
    for table, date_column in zip(EVENT_TABLES, ["START", "START", "DATE"]):
        check_events(db, table, date_column)
    fix_stop_dates(db, "conditions")
    fix_stop_dates(db, "medications")
    add_generic_names(db)
    normalize_labs(db)
