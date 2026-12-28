# Clinical Data Platform

> **Dumroo Hackathon 2026 — Problem 3**  
> An end-to-end clinical data pipeline that transforms four raw CSV exports into a cleaned, pseudonymised DuckDB warehouse with a full audit log and a privacy-hardened, count-only Query API.

---

## What It Solves

Clinical datasets are messy, sensitive, and vulnerable to re-identification—even when direct identifiers are removed. This platform solves all three problems in one reproducible pipeline:

1. **Data Quality & Auditing:** Validates, deduplicates, and normalises raw clinical tables while recording every rejected, removed, or modified row in `output/issues.csv`.
2. **In-Memory De-identification:** Processes raw identifiers strictly in memory—never writing PII to disk—and outputs an HMAC-pseudonymised, date-shifted `output/clinical.duckdb`.
3. **Privacy-Preserving Analytics:** Exposes a count-only FastAPI service guarded against small-cell disclosure and **differencing (subtraction) attacks**.

### Target Research Question

> *How many adult patients (aged 18+ at their first metformin prescription) diagnosed with Type 2 Diabetes (SNOMED `44054006`) recorded an elevated HbA1c (`4548-4` > `5.7%`) after starting metformin?*

---

## Architecture

```mermaid
flowchart LR
    CSV["Raw CSVs<br/>(patients, conditions,<br/>medications, observations)"] --> Ingest["1. Ingest<br/>(pipeline/ingest.py)"]
    Ingest --> Normalize["2. Normalize & Audit<br/>(pipeline/normalize.py)"]
    Normalize -->|Audit trail| Issues["output/issues.csv"]
    Normalize --> Privacy["3. Pseudonymise & Shift<br/>(pipeline/privacy.py)"]
    Key["secret.key<br/>(auto-generated, gitignored)"] --> Privacy
    Privacy --> DB["output/clinical.duckdb<br/>(de-identified)"]
    DB --> API["4. Count-Only FastAPI<br/>(api.py + pipeline/guard.py)"]
    History["output/query_history.json"] <--> API
```

### Pipeline Stages

| Stage | Module | What Happens |
|---|---|---|
| **Ingest** | `pipeline/ingest.py` | Loads all four CSVs into an in-memory DuckDB instance as text, verifies required columns, and logs malformed CSV rows to `issues` without storing raw patient data. |
| **Normalize** | `pipeline/normalize.py` | Removes exact duplicates; drops blank/conflicting patient IDs, impossible dates, and pre-birth events; blanks invalid `DEATHDATE`/`STOP` dates; maps RxNorm drug codes to generic names via `pipeline/drug_map.csv`; standardises lab units (e.g., HbA1c `mmol/mol` → `%`, Globulin `g/L` → `g/dL`, `[iU]/L` → `U/L`, `mL/min` → `mL/min/{1.73_m2}`); and drops implausible HbA1c values (`< 2` or `> 25`). |
| **Pseudonymise** | `pipeline/privacy.py` | Replaces `Id`, `SSN`, `DRIVERS`, `PASSPORT`, `FIRST`/`LAST`, and `ADDRESS` with HMAC-SHA256 pseudonyms (`P_`, `SSN_`, `DL_`, `PASS_`, `NAME_`, `ADDR_`). Shifts all dates per patient by a deterministic `1–365` days into the past while preserving exact `age_at_start` (including Feb 29 → Mar 1 leap-year handling) and relative event intervals. |
| **Query Guard** | `pipeline/guard.py` | Enforces `MIN_COUNT = 10` on every response and blocks **subtraction attacks** by refusing any query whose underlying patient set differs from a previously answered query by `1–9` patients. |

---

## Quickstart

### 1. Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run the Pipeline

```bash
python run.py --data <folder-with-the-four-csv-files>
```

On the first run, a 32-byte `secret.key` is generated automatically in the project root (excluded from Git). The pipeline prints a summary of rows affected by each rule, rows kept per table, and the research answer, and writes:

- `output/clinical.duckdb` — de-identified clinical database
- `output/issues.csv` — complete audit log of every rejected, removed, or changed row (`table_name`, `line`, `action`, `reason`)

---

## Query API

Start the FastAPI server after running the pipeline:

```bash
uvicorn api:create_app --factory
```

Interactive Swagger docs are available at **http://127.0.0.1:8000/docs**.

### Endpoints

| Endpoint | Example | Notes |
|---|---|---|
| `GET /research` | `/research` | Returns the cohort count for the research question (pre-registered at startup so later queries cannot block it). |
| `GET /count/diagnosis` | `/count/diagnosis?code=44054006` | Distinct patients with a matching SNOMED diagnosis code (`1–18` digits). |
| `GET /count/drug` | `/count/drug?name=metformin` | Distinct patients prescribed a drug matching `generic_name` (`3–60` chars). |
| `GET /count/lab` | `/count/lab?code=4548-4&above=7.0` | Distinct patients with a numeric lab result above the threshold (`above` must be in `0.5` steps, `0–100000`). |

### Privacy Protections

- **Small-group suppression:** Counts below `10` return `403 Forbidden`.
- **Differencing protection:** Queries whose result set differs from an earlier query by `1–9` patients return `403 Forbidden`. Query set history is persisted in `output/query_history.json`.
- **Strict input validation:** Malformed parameters (e.g., non-stepped thresholds, `NaN`, or SQL-like strings) return `422 Unprocessable Entity`.

---

## Verification & Testing

### Automated Test Suite

Runs unit and API tests against synthetic fixtures containing malformed rows, date-shifting checks, small-group suppression, subtraction attacks, and invalid query parameters:

```bash
python -m pytest -v
```

### Independent Cross-Check

Computes the research answer directly from the raw CSV files using pure Python (no DuckDB or pipeline code) to independently verify the warehouse result:

```bash
python check.py <data-folder>
```

---

## Project Structure

```text
.
├── api.py                  # FastAPI count-only query service
├── check.py                # Independent pure-Python verification of the research answer
├── run.py                  # CLI entrypoint for the end-to-end pipeline
├── requirements.txt        # Python dependencies
├── pipeline/
│   ├── ingest.py           # Raw CSV loading & malformed-row logging
│   ├── normalize.py        # Deduplication, date/unit cleaning, & issue tracking
│   ├── privacy.py          # HMAC pseudonymisation & per-patient date shifting
│   ├── guard.py            # Small-group & subtraction-attack query guard
│   ├── research.py         # Parameterised research question query
│   └── drug_map.csv        # RxNorm code → generic drug name mapping
└── tests/
    └── test_bad_inputs.py  # Pipeline, privacy, & API security tests
```

---

## Data Credit

**Coherent Data Set**, MITRE (CC BY 4.0). All patient records are synthetic. Raw data files are not included in this repository.
