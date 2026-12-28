# Clinical Data Platform

> **Dumroo Hackathon 2026 — Problem 3**  
> An end-to-end clinical data pipeline that transforms four raw CSV exports into a cleaned, pseudonymised DuckDB warehouse with an audit log, a count-only Query API, and a custom Clinical Research Dashboard.

---

## What It Solves

Clinical datasets are messy, sensitive, and vulnerable to re-identification—even when direct identifiers are removed. This platform addresses three core needs in one reproducible pipeline:

1. **Data Quality & Auditing:** Validates, deduplicates, and normalises raw clinical tables while recording rejected, removed, and corrected rows in `output/issues.csv`.
2. **In-Memory Processing & Pseudonymisation:** The pipeline processes raw identifiers in an in-memory workflow. Original identifiers are not written into the generated clinical database; only pseudonymised records and non-identifying audit metadata are retained in generated outputs.
3. **Count-Only Clinical Analytics:** Exposes a count-only FastAPI service and dashboard. The API includes minimum-group suppression and a query-overlap guard that helps reduce simple differencing attacks. These controls do not guarantee protection against every possible multi-query disclosure attack.

### Target Research Question

> *How many adult patients (aged 18+ at their first metformin prescription) diagnosed with Type 2 Diabetes (SNOMED `44054006`) recorded an elevated HbA1c (`4548-4` > `5.7%`) after starting metformin?*

Important definitions enforced by both the pipeline and `check.py`:
- Type 2 Diabetes SNOMED code: `44054006`
- HbA1c LOINC code: `4548-4`
- Threshold strictly greater than `5.7%`
- Patient must be at least `18` years old when first starting metformin
- HbA1c measurement must occur on a strictly later calendar day than the first metformin date

**Verified result on the official dataset:** **66** qualifying patients.

---

## Architecture

```mermaid
flowchart LR
    CSV["Raw CSVs<br/>(patients, conditions,<br/>medications, observations)"] --> Ingest["1. Ingest<br/>(pipeline/ingest.py)"]
    Ingest --> Normalize["2. Normalize & Audit<br/>(pipeline/normalize.py)"]
    Normalize -->|Audit metadata| Issues["output/issues.csv"]
    Normalize --> Privacy["3. Pseudonymise & Shift<br/>(pipeline/privacy.py)"]
    Key["secret.key<br/>(auto-generated, gitignored)"] --> Privacy
    Privacy --> DB["output/clinical.duckdb<br/>(pseudonymised)"]
    DB --> API["4. FastAPI & Dashboard<br/>(api.py + static/ + pipeline/guard.py)"]
    History["output/query_history.json"] <--> API
```

Generated outputs written to `output/`:
- `output/clinical.duckdb` — pseudonymised, date-shifted DuckDB database
- `output/issues.csv` — audit log (`table_name`, `line`, `action`, `reason`)
- `output/query_history.json` — persisted patient-ID sets used by the query-overlap guard

The local `secret.key` is generated automatically on first run and must remain excluded from Git. Raw input CSV files are read only and are never deleted or modified.

### Pipeline Stages

| Stage | Module | What Happens |
|---|---|---|
| **Ingest** | `pipeline/ingest.py` | Loads all four CSVs into an in-memory DuckDB instance as text (`all_varchar = true`), verifies required columns, trims whitespace (turning whitespace-only fields blank), and logs malformed CSV rows (line number and error type only) to `issues`. |
| **Normalize** | `pipeline/normalize.py` | Removes exact duplicates; drops blank/conflicting patient IDs, impossible/future dates, pre-birth events, and blank codes; blanks invalid `DEATHDATE` and `STOP` dates while keeping rows; maps RxNorm drug codes to generic names via `pipeline/drug_map.csv` (falling back to lowercase `DESCRIPTION`); corrects unit labels (Globulin `< 10` `g/L` → `g/dL`, `[iU]/L` → `U/L`, eGFR `mL/min` → `mL/min/{1.73_m2}`); numerically converts HbA1c `mmol/mol` → `%` (`round(value / 10.929 + 2.15, 1)`) and Globulin `>= 10` `g/L` → `g/dL`; enforces one unit per numeric test; and drops implausible HbA1c values (`< 2` or `> 25`). |
| **Pseudonymise** | `pipeline/privacy.py` | Replaces `Id`, `SSN`, `DRIVERS`, `PASSPORT`, `FIRST`/`LAST`, and `ADDRESS` with HMAC-SHA256 pseudonyms (`P_`, `SSN_`, `DL_`, `PASS_`, `NAME_`, `ADDR_`); drops location and extra identifying fields via an explicit column allow-list; computes `age_at_start` from real dates (Feb 29 → Mar 1 in non-leap years); and shifts all dates per patient by a deterministic `1–365` days into the past. |
| **Query Guard** | `pipeline/guard.py` | Enforces `MIN_COUNT = 10` on every count response and refuses any query whose patient set has a symmetric difference of `1–9` patients against a previously answered query. |

---

## Quickstart

### 1. Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run the Pipeline

Supply a data folder containing the four required CSV files (`patients.csv`, `conditions.csv`, `medications.csv`, `observations.csv`). The source dataset is not included in this repository.

```bash
python run.py --data <folder-with-the-four-csv-files>
```

On the first run, a 32-byte `secret.key` is generated locally in the project root (excluded from Git). Preserve `secret.key` between runs if consistent pseudonyms are required for the same dataset. The pipeline prints a summary of rows affected by each rule, rows kept per table, and the research answer, and writes `output/clinical.duckdb` and `output/issues.csv`.

---

## Clinical Research Dashboard

After running the pipeline, start the FastAPI server:

```bash
uvicorn api:create_app --factory
```

Open the dashboard at **http://127.0.0.1:8000/** (interactive Swagger docs remain available at **http://127.0.0.1:8000/docs** for technical users).

The dashboard contains six sections:
1. **Overview** — retained records, audit summary, and pipeline status.
2. **Data Processing** — cleaning and normalisation rules with live audit counts.
3. **Privacy** — pseudonymisation, date shifting, and query-disclosure controls.
4. **Research Question** — predefined research question, calculation steps, and verified result.
5. **Query Explorer** — guided dropdown-based queries for diagnoses, medications, and laboratory results, allowing users to select familiar clinical terms rather than entering clinical codes manually.
6. **Validation & Bad Inputs** — examples of invalid inputs and live privacy guardrails.

---

## Query API

### Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /` | Serves the clinical research dashboard |
| `GET /summary` | Returns aggregate dataset and audit statistics |
| `GET /options` | Returns supported diagnosis, medication, and laboratory selections for dropdowns |
| `GET /research` | Returns the predefined research question result (pre-registered at startup) |
| `GET /count/diagnosis` | Returns distinct patient count for a diagnosis (`code`, 1–18 digits) |
| `GET /count/drug` | Returns distinct patient count for a medication (`name`, 3–60 chars) |
| `GET /count/lab` | Returns distinct patient count above a laboratory threshold (`code`, `above`) |

`/summary` and `/options` return aggregate counts or selection metadata only—never individual patient records.

### Query Explorer and Medication Semantics

- **Medication matching (`GET /count/drug`):** Matches `contains(generic_name, lower(name))`. Because this uses substring matching rather than exact equality, querying a single ingredient name (such as `metformin`) can also include combination products whose `generic_name` contains that term.
- **Laboratory thresholds (`GET /count/lab`):** Accepts `above` between `0` and `100000` in strict `0.5` steps (`THRESHOLD_STEP = 0.5`).

### Privacy Protections

- **Minimum group size of 10:** Counts below `10` return `403 Forbidden`.
- **Query-overlap guard:** Compares each query's patient set against previously answered sets persisted in `output/query_history.json` and refuses any query whose symmetric difference with an earlier answer is `1–9` patients (`403 Forbidden`). This helps reduce simple differencing attacks, though multi-query disclosure attacks across three or more queries remain possible.
- **Strict input validation:** Malformed parameters (e.g., non-`0.5`-step thresholds, `NaN`, SQL-like strings, or short drug names) return `422 Unprocessable Entity`.
- **Scope & deployment limits:** Pseudonymisation is not full anonymisation, and the API has no authentication or rate limiting.

---

## Verification & Testing

### Automated Test Suite

Runs automated tests against synthetic 40-patient fixtures covering malformed/bad inputs, identifier removal, date-shifting invariance, small-group suppression, overlap refusal, invalid parameters, dashboard loading, and `/options` metadata:

```bash
python -m pytest -v
```

*(16 tests pass on synthetic fixtures; live browser verification of the dashboard UI has not yet been completed.)*

### Independent Cross-Check

Computes the research answer directly from the raw CSV files using pure Python (without DuckDB or pipeline code) to independently verify the warehouse result:

```bash
python check.py <data-folder>
```

Both the main pipeline (`output/clinical.duckdb`) and `check.py` return **66** on the official dataset.

---

## Project Structure

```text
.
├── api.py                  # FastAPI count-only query service & dashboard host
├── check.py                # Independent pure-Python verification of the research answer
├── conftest.py             # Pytest configuration
├── requirements.txt        # Python dependencies
├── run.py                  # CLI entrypoint for the end-to-end pipeline
├── README.md
├── REPORT.md
├── static/
│   ├── index.html          # Clinical Research Dashboard
│   ├── styles.css          # Dashboard styles
│   └── app.js              # Dashboard & Query Explorer client logic
├── pipeline/
│   ├── __init__.py
│   ├── ingest.py           # Raw CSV loading & malformed-row logging
│   ├── normalize.py        # Deduplication, date/unit cleaning, & issue tracking
│   ├── privacy.py          # HMAC pseudonymisation & per-patient date shifting
│   ├── guard.py            # Small-group & overlap query guard
│   ├── research.py         # Parameterised research question query
│   └── drug_map.csv        # RxNorm code → generic drug name mapping (161 entries)
├── tests/
│   ├── fixtures/
│   └── test_bad_inputs.py  # Pipeline, privacy, API, & dashboard endpoint tests
└── tools/
    ├── profile_data.py
    └── profile_more.py
```

---

## Data Credit

Coherent Data Set, MITRE (CC BY 4.0). All patient records are synthetic. Raw data files are not included in this repository.
