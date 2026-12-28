"""Count-only query API.

Run: uvicorn api:create_app --factory
"""
import collections
import csv
import pathlib

import duckdb
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from pipeline.guard import QueryGuard, Refused
from pipeline.research import MIN_COUNT, matching_patients

DATABASE = pathlib.Path("output/clinical.duckdb")
HISTORY = pathlib.Path("output/query_history.json")
STATIC_DIR = pathlib.Path(__file__).parent / "static"
PAGE = STATIC_DIR / "index.html"
THRESHOLD_STEP = 0.5


def create_app(database: pathlib.Path = DATABASE,
               history: pathlib.Path = HISTORY) -> FastAPI:
    if not database.exists():
        raise SystemExit(f"{database} not found. Run run.py first.")
    db = duckdb.connect(str(database), read_only=True)
    guard = QueryGuard(history)
    app = FastAPI(title="Clinical count API")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    def answer(patients: set[str]) -> dict[str, int]:
        try:
            return {"count": guard.release(patients)}
        except Refused as reason:
            raise HTTPException(403, f"Refused: {reason}.") from None

    def select(sql: str, *values) -> set[str]:
        # A cursor per request: one DuckDB connection must not be shared by threads.
        return {row[0] for row in db.cursor().execute(sql, list(values)).fetchall()}

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(PAGE)

    @app.get("/summary")
    def summary():
        cursor = db.cursor()
        tables = {
            name: cursor.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for name in ("patients", "conditions", "medications", "observations")
        }
        issues_path = database.parent / "issues.csv"
        issue_counts: collections.Counter[tuple[str, str, str]] = collections.Counter()
        if issues_path.is_file():
            with issues_path.open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    issue_counts[(row["table_name"], row["action"], row["reason"])] += 1
        return {
            "database_ready": True,
            "tables": tables,
            "total_retained": sum(tables.values()),
            "issues_available": issues_path.is_file(),
            "issues": [
                {"table": table, "action": action, "reason": reason, "count": count}
                for (table, action, reason), count in sorted(issue_counts.items())
            ],
            "privacy": {
                "min_count": MIN_COUNT,
                "query_history_count": len(guard.history),
            },
        }

    @app.get("/options")
    def options():
        cursor = db.cursor()
        cond_rows = cursor.execute(
            "SELECT code, min(description) AS label "
            "FROM conditions "
            "WHERE regexp_matches(code, '^\\d{1,18}$') AND description IS NOT NULL "
            "GROUP BY code "
            "HAVING count(DISTINCT patient_id) >= ? "
            "ORDER BY lower(min(description)), code",
            [MIN_COUNT],
        ).fetchall()
        med_rows = cursor.execute(
            "SELECT generic_name "
            "FROM medications "
            "WHERE length(generic_name) BETWEEN 3 AND 60 "
            "  AND regexp_matches(generic_name, '^[A-Za-z0-9 /-]+$') "
            "GROUP BY generic_name "
            "HAVING count(DISTINCT patient_id) >= ? "
            "ORDER BY lower(generic_name)",
            [MIN_COUNT],
        ).fetchall()
        lab_rows = cursor.execute(
            "SELECT code, min(description) AS label, min(unit) AS unit "
            "FROM observations "
            "WHERE value_num IS NOT NULL "
            "  AND regexp_matches(code, '^\\d{1,7}-\\d$') "
            "  AND unit IS NOT NULL "
            "  AND description IS NOT NULL "
            "GROUP BY code "
            "HAVING count(DISTINCT patient_id) >= ? "
            "ORDER BY lower(min(description)), code",
            [MIN_COUNT],
        ).fetchall()

        def format_diagnosis(code: str, label: str) -> str:
            if code == "44054006" and label.strip().lower() == "diabetes":
                return "Type 2 Diabetes"
            return label.strip()

        def format_med(name: str) -> str:
            return " / ".join(part.strip().title() for part in name.split("/"))

        def format_lab(code: str, label: str) -> str:
            if code == "4548-4":
                return "HbA1c (Hemoglobin A1c)"
            return label.strip()

        return {
            "diagnoses": [
                {"code": code, "label": format_diagnosis(code, label)}
                for code, label in cond_rows
            ],
            "medications": [
                {"value": name, "label": format_med(name)}
                for (name,) in med_rows
            ],
            "labs": [
                {"code": code, "label": format_lab(code, label), "unit": unit}
                for code, label, unit in lab_rows
            ],
        }

    @app.get("/research")
    def research():
        return answer(matching_patients(db.cursor()))

    @app.get("/count/diagnosis")
    def diagnosis(code: str = Query(pattern=r"^\d{1,18}$")):
        return answer(select(
            "SELECT DISTINCT patient_id FROM conditions WHERE code = ?", code))

    @app.get("/count/drug")
    def drug(name: str = Query(min_length=3, max_length=60,
                               pattern=r"^[A-Za-z0-9 /-]+$")):
        return answer(select(
            "SELECT DISTINCT patient_id FROM medications "
            "WHERE contains(generic_name, lower(?))", name))

    @app.get("/count/lab")
    def lab(above: float = Query(ge=0, le=100000, allow_inf_nan=False),
            code: str = Query(pattern=r"^\d{1,7}-\d$")):
        if above % THRESHOLD_STEP:
            raise HTTPException(422, f"'above' must be a multiple of {THRESHOLD_STEP}.")
        return answer(select(
            "SELECT DISTINCT patient_id FROM observations "
            "WHERE code = ? AND value_num > ?", code, above))

    # The research answer is registered first, so later queries cannot block it.
    try:
        guard.release(matching_patients(db.cursor()))
    except Refused:
        pass
    return app
