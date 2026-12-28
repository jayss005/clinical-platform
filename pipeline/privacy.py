"""Replace identifiers, shift dates and save only de-identified tables."""
import datetime
import hashlib
import hmac
import pathlib
import secrets

import duckdb

KEY_FILE = pathlib.Path(__file__).resolve().parent.parent / "secret.key"


def load_key(path: pathlib.Path = KEY_FILE) -> bytes:
    """Read the secret key, creating it on the first run."""
    if not path.exists():
        path.write_bytes(secrets.token_bytes(32))
    key = path.read_bytes()
    if len(key) < 32:
        raise SystemExit(f"{path.name} is too short. Delete it to create a new one.")
    return key


def digest(key: bytes, field: str, value: str) -> str:
    return hmac.new(key, f"{field}:{value}".encode(), hashlib.sha256).hexdigest()


def pseudonym(key: bytes, prefix: str, value: str | None) -> str | None:
    """Stable made-up ID. A blank stays blank."""
    return None if value is None else f"{prefix}_{digest(key, prefix, value)[:16]}"


def shift_days(key: bytes, patient: str) -> int:
    """One offset per patient, 1 to 365 days into the past."""
    return -(1 + int(digest(key, "shift", patient), 16) % 365)


def age_on(birth: str, day: str) -> str:
    """SQL for completed years, calculated from the real (unshifted) dates.

    Someone born on 29 February has their birthday on 1 March in other years.
    """
    return (f"CAST(year({day}) - year({birth}) - CASE WHEN "
            f"(month({day}), day({day})) < (month({birth}), day({birth})) "
            "THEN 1 ELSE 0 END AS INTEGER)")


def build_id_map(db, key: bytes, shift_dates: bool) -> None:
    rows = db.execute("""SELECT p.patient, r."SSN", r."DRIVERS", r."PASSPORT",
            nullif(concat_ws(' ', r."FIRST", r."LAST"), ''), r."ADDRESS"
        FROM patients p JOIN raw_patients r USING (line)""").fetchall()
    db.execute("""CREATE TABLE id_map (patient TEXT, patient_id TEXT, ssn_id TEXT,
        drivers_id TEXT, passport_id TEXT, name_id TEXT, address_id TEXT,
        offset_days INTEGER)""")
    values = [
        (patient, pseudonym(key, "P", patient), pseudonym(key, "SSN", ssn),
         pseudonym(key, "DL", drivers), pseudonym(key, "PASS", passport),
         pseudonym(key, "NAME", name), pseudonym(key, "ADDR", address),
         shift_days(key, patient) if shift_dates else 0)
        for patient, ssn, drivers, passport, name, address in rows
    ]
    if values:
        db.executemany("INSERT INTO id_map VALUES (?, ?, ?, ?, ?, ?, ?, ?)", values)


def safe_queries() -> dict[str, str]:
    """Each output table lists its columns, so nothing else can slip through."""
    event = "JOIN id_map m ON m.patient = t.PATIENT"
    stops = """m.patient_id, t.event_date + m.offset_days AS start_date,
        t.stop_date + m.offset_days AS stop_date, t.CODE AS code"""
    age = f"{age_on('t.birth_date', 't.event_date')} AS age_at_start"
    return {
        "patients": """SELECT m.patient_id, m.name_id, m.ssn_id, m.drivers_id,
            m.passport_id, m.address_id, p.birth_date + m.offset_days AS birth_date,
            p.death_date + m.offset_days AS death_date
            FROM patients p JOIN id_map m USING (patient)""",
        "conditions": f"""SELECT {stops}, t.DESCRIPTION AS description, {age}
            FROM conditions t {event}""",
        "medications": f"""SELECT {stops}, t.generic_name, {age}
            FROM medications t {event}""",
        "observations": f"""SELECT m.patient_id,
            t.event_date + m.offset_days AS date, t.CODE AS code,
            t.DESCRIPTION AS description, t.value_num, t.UNITS AS unit
            FROM observations t {event}""",
    }


def save_private(db: duckdb.DuckDBPyConnection, target: pathlib.Path,
                 key: bytes, shift_dates: bool = True) -> None:
    """Write the de-identified tables to a new database file."""
    build_id_map(db, key, shift_dates)
    target.unlink(missing_ok=True)
    path = target.as_posix().replace("'", "''")
    db.execute(f"ATTACH '{path}' AS safe")
    for table, query in safe_queries().items():
        db.execute(f"CREATE TABLE safe.{table} AS {query}")
    db.execute("DETACH safe")
