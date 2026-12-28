# Clinical Data Platform — Design Report

> **Dumroo Hackathon 2026 — Problem 3**

---

## Design

**Pipeline flow:**  
`Load as text` → `Validate` → `Normalise` → `Pseudonymise & shift dates` → `DuckDB` → `Count API`

Raw patient identifiers are processed in memory and are not written to the generated clinical database. Only pseudonymised clinical records and non-identifying audit metadata are retained in the generated outputs.

### Data Cleaning Rules (Official Data)

| Rule | Rows Affected |
|---|---:|
| Exact duplicate observations removed | 1,249 |
| Medication `STOP` dates before `START` blanked; rows retained | 70 |
| Globulin unit labels corrected from `g/L` to `g/dL` | 12,773 |
| eGFR unit labels corrected from `mL/min` to `mL/min/{1.73_m2}` | 14,640 |
| `[iU]/L` labels corrected to `U/L` | 30 |

Unit-label corrections are distinct from numerical conversions: Globulin values under 10 labelled `g/L`, eGFR `mL/min` labels, and `[iU]/L` enzyme labels were relabelled without altering their numeric values. HbA1c values reported in `mmol/mol` are numerically converted to `%` (`round(value / 10.929 + 2.15, 1)`), though no rows in the official dataset triggered that conversion.

### Audit Summary

From `output/issues.csv` on the official dataset:

- **Corrected and retained:** 27,513
- **Removed:** 1,249
- **Rejected:** 0
- **Total audit entries:** 28,762

Audit entries and unique affected records are not necessarily interchangeable, because a single record can trigger more than one rule or audit entry.

### Privacy & Correctness

- **Pseudonymisation:** Direct identifiers (`Id`, `SSN`, `DRIVERS`, `PASSPORT`, `FIRST`/`LAST`, `ADDRESS`) are replaced with stable keyed HMAC-SHA256 pseudonyms (`P_`, `SSN_`, `DL_`, `PASS_`, `NAME_`, `ADDR_`). Location-related and extra identifying fields (city, ZIP, coordinates, birthplace, and free-text lab values) are dropped via an explicit column allow-list. Pseudonymisation is not anonymisation.
- **Date shifting & age:** Each patient receives one deterministic offset of 1–365 days into the past. `age_at_start` is calculated from real (unshifted) dates before shifting, treating February 29 birthdays as March 1 in non-leap years.
- **Count-only API & guardrails:** Every endpoint returns only aggregate counts (no row-level records), enforces a minimum group size of 10, and applies an overlap guard.
- **Overlap guard:** Refuses a query when the symmetric difference between its patient set and a previously answered query's patient set contains between 1 and 9 patients. This helps reduce simple differencing attacks but does not provide a formal guarantee against every possible multi-query disclosure attack.

### Research Answer & Independent Cross-Check

- **Result:** **66 qualifying patients.**
- The main pipeline research calculation (`pipeline/research.py`) against `output/clinical.duckdb` returns **66**.
- `check.py` independently calculates the research answer directly from the original CSV files using pure Python, without reusing the DuckDB research calculation, and also returns **66**.
- A synthetic test fixture in `tests/test_bad_inputs.py` verifies that consistent per-patient date shifting does not change the research result.

---

## My Own Features

1. **Query-overlap guard (`pipeline/guard.py`):** Refuses any query whose patient set has a symmetric difference of 1 to 9 patients against a previously answered query. It is an additional protection against simple differencing attacks rather than a complete formal privacy mechanism.
2. **Independent pure-Python research calculation (`check.py`):** Implemented separately from the DuckDB pipeline directly over the raw CSVs. Both implementations return **66**, providing corroboration through an independent implementation cross-check rather than mathematical proof that both interpretations are correct.

---

## Limits

- **Pseudonymised, not anonymous:** Pseudonymised data may still be vulnerable to re-identification through rare attribute combinations.
- **Multi-query attacks:** Combining three or more queries can still reveal small groups; the overlap guard does not prevent all multi-query disclosure attacks.
- **No access control:** There is no authentication or rate limiting; an unauthenticated user can query freely or block others' queries by populating query history.
- **Unit inference:** For most laboratory tests, the most common unit in the input folder is inferred as the standard unit.
- **Assumptions:** The HbA1c plausible range (2–25%) and the eGFR unit merge (`mL/min` to `mL/min/{1.73_m2}`) are explicit normalisation assumptions.
- **Free text:** Arbitrary identifying information embedded in free-text description fields may not be detected.

---

## Left Out, and Why

| Feature | Decision |
|---|---|
| Machine learning | Not required because this problem focuses on data cleaning, privacy and aggregate querying rather than prediction. |
| Differential privacy | Not implemented; it could provide stronger privacy protection but introduces noise into exact counts. |
| Authentication and rate limiting | Not implemented to keep the hackathon scope focused; these remain deployment limitations. |
| Advanced free-text detection | Not implemented; identifying information embedded in arbitrary free text may not be detected. |

---

## AI Log

### What AI Was Used For
- Analysing the problem, design choices, the pipeline, API and test code, and the drug-name map (**Claude**).
- Placing files and writing `check.py` (**Antigravity**).

### What AI Got Wrong, Changed, or Rejected
- AI's first privacy plan dropped names and addresses — changed to keyed HMAC pseudonyms, as the brief asks.
- AI first rejected HbA1c in `mmol/mol` — after reviewing alternatives, changed to converting it to `%`.
- AI's first query treated a 29 February birthday as 28 February — changed to 1 March in non-leap years.
- The first attempt to create `check.py` left only a placeholder — caught during execution when running it printed nothing.

### What I Checked Myself
- Ran the data pipeline (`run.py`).
- Compared retained row counts and audit entries against `output/issues.csv` and the data profile.
- Ran automated tests (`python -m pytest -v`, 16 passed on synthetic fixtures).
- Compared the main research result (`66`) with the independent pure-Python calculation (`check.py`, `66`).
- Verified representative medication mappings (such as metformin) via the pipeline and tests; the 161-entry `pipeline/drug_map.csv` was not manually validated exhaustively.
