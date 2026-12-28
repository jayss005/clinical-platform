# Clinical Data Platform — Design Report

> **Dumroo Hackathon 2026 — Problem 3**

---

## Design

**Pipeline flow:**  
`Load as text` → `Validate` → `Normalise` → `Pseudonymise & shift dates` → `DuckDB` → `Count API`

All cleaning happens in memory; only de-identified tables are saved to disk.

### Data Cleaning Rules (Official Data)

| Rule | Rows Affected |
|---|---|
| Exact repeats removed (observations) | 1,249 |
| `STOP` before `START` blanked, row kept | 70 |
| Globulin wrongly labelled `g/L`, relabelled `g/dL` | 12,773 |
| eGFR `mL/min` renamed to `mL/min/{1.73_m2}` | 14,640 |
| `[iU]/L` renamed to `U/L` | 30 |

### Privacy & Correctness

- **Identifiers:** The identifiers named in the brief become keyed HMAC IDs. City, ZIP, coordinates, birthplace, and text lab answers are dropped.
- **Date shifting:** Each patient gets one date offset. Age is calculated from real dates first (29 February birthdays count from 1 March).
- **Research answer:** **66** — verified to be the same with and without date shifting on test data.

---

## My Own Features

1. **Overlap guard:** Refuses any query whose patient group differs from an earlier answer by 1 to 9 people.  
   *Idea:* Query-set overlap control from statistical database security, suggested by AI while we discussed subtraction attacks.
2. **Independent second calculation (`check.py`):** Written by a different AI tool from the question alone. Both give **66**.  
   *Idea:* Double programming in clinical trials.

---

## Limits

- **Pseudonymised, not anonymous:** Rare combinations of attributes could still identify someone.
- **Multi-query attacks:** Three or more queries can still be combined to reveal a small group. A stronger answer would be differential privacy or a fixed set of approved queries.
- **No access control:** A user can block others by querying first. The API has no login or rate limit.
- **Unit inference:** For most lab tests, the most common unit is taken as correct.
- **Assumptions:** The HbA1c range (2 to 25%) and the eGFR unit merge are our assumptions.
- **Free text:** Free text typed into description columns would not be detected.

---

## Left Out, and Why

- **Machine learning:** Nothing to predict.
- **Custom frontend:** The API's built-in docs page is enough.
- **Noise or rounding:** It would make correct counts inexact.

---

## AI Log

### What AI Was Used For
- Analysing the problem, design choices, the pipeline, API and test code, and the drug-name map (**Claude**).
- Placing files and writing `check.py` (**Antigravity**).

### What AI Got Wrong, Changed, or Rejected
- AI's first privacy plan dropped names and addresses — changed to made-up IDs, as the brief asks.
- AI first rejected HbA1c in `mmol/mol` — after reviewing alternatives, changed to converting it.
- AI's first query treated a 29 February birthday as 28 February — changed to 1 March.
- The first attempt to create `check.py` left only a placeholder — caught because running it printed nothing.

### What I Checked Myself
- Ran the pipeline and tests.
- Compared row counts with the data profile.
- Drug names checked: *(add notes here)*
