"""The research question, with its inputs kept separate from the query."""
import dataclasses

import duckdb

MIN_COUNT = 10  # smaller counts are never shown


@dataclasses.dataclass(frozen=True)
class Question:
    drug: str = "metformin"
    min_age: int = 18
    condition_code: str = "44054006"
    lab_code: str = "4548-4"
    unit: str = "%"
    above: float = 5.7


SQL = """
WITH first_dose AS (
    SELECT patient_id, min(start_date) AS first_date,
           arg_min(age_at_start, start_date) AS age
    FROM medications
    WHERE contains(lower(generic_name), lower($drug))
    GROUP BY patient_id
)
SELECT f.patient_id
FROM first_dose f
WHERE f.age >= $min_age
  AND EXISTS (SELECT 1 FROM conditions c
              WHERE c.patient_id = f.patient_id AND c.code = $condition_code)
  AND EXISTS (SELECT 1 FROM observations o
              WHERE o.patient_id = f.patient_id AND o.code = $lab_code
                AND o.unit = $unit AND o.value_num > $above
                AND o.date > f.first_date)
"""


def matching_patients(db: duckdb.DuckDBPyConnection,
                      question: Question = Question()) -> set[str]:
    """Pseudonymous IDs, for internal use only. Never return them to a caller."""
    rows = db.execute(SQL, dataclasses.asdict(question)).fetchall()
    return {row[0] for row in rows}


def count_patients(db: duckdb.DuckDBPyConnection, question: Question = Question()) -> int:
    """Exact count. Pass it through safe_count before showing it."""
    return len(matching_patients(db, question))


def safe_count(count: int) -> str:
    return f"fewer than {MIN_COUNT}" if count < MIN_COUNT else str(count)
