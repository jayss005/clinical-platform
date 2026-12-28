"""Count-only query API.

Run: uvicorn api:create_app --factory
"""
import pathlib
import re

import duckdb
from fastapi import FastAPI, HTTPException, Query

from pipeline.guard import QueryGuard, Refused
from pipeline.research import matching_patients

DATABASE = pathlib.Path("output/clinical.duckdb")
HISTORY = pathlib.Path("output/query_history.json")
THRESHOLD_STEP = 0.5


def create_app(database: pathlib.Path = DATABASE,
               history: pathlib.Path = HISTORY) -> FastAPI:
    if not database.exists():
        raise SystemExit(f"{database} not found. Run run.py first.")
    db = duckdb.connect(str(database), read_only=True)
    guard = QueryGuard(history)
    app = FastAPI(title="Clinical count API")

    def answer(patients: set[str]) -> dict[str, int]:
        try:
            return {"count": guard.release(patients)}
        except Refused as reason:
            raise HTTPException(403, f"Refused: {reason}.") from None

    def select(sql: str, *values) -> set[str]:
        # A cursor per request: one DuckDB connection must not be shared by threads.
        return {row[0] for row in db.cursor().execute(sql, list(values)).fetchall()}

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
