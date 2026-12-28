"""Independent second calculation of the research answer."""
import csv, datetime, pathlib, sys

folder = pathlib.Path(sys.argv[1])
parse_date = lambda s: datetime.date.fromisoformat(s[:10])

# 1. Load patient birth dates by Id.
births = {}
with (folder / "patients.csv").open(encoding="utf-8", newline="") as f:
    for row in csv.DictReader(f):
        births[row["Id"]] = parse_date(row["BIRTHDATE"])
# 2. Collect patients diagnosed with type 2 diabetes (SNOMED 44054006).
diabetic = set()
with (folder / "conditions.csv").open(encoding="utf-8", newline="") as f:
    for row in csv.DictReader(f):
        if row["CODE"] == "44054006":
            diabetic.add(row["PATIENT"])
# 3. Find each diabetic patient's earliest metformin start date.
first_metformin = {}
with (folder / "medications.csv").open(encoding="utf-8", newline="") as f:
    for row in csv.DictReader(f):
        pid = row["PATIENT"]
        if pid in diabetic and "metformin" in row["DESCRIPTION"].lower():
            d = parse_date(row["START"])
            if pid not in first_metformin or d < first_metformin[pid]:
                first_metformin[pid] = d
# 4. Keep patients aged 18+ on their first metformin date (Feb 29 -> Mar 1 in non-leap years).
eligible = {}
for pid, d in first_metformin.items():
    b = births.get(pid)
    if b and d.year - b.year - ((d.month, d.day) < (b.month, b.day)) >= 18:
        eligible[pid] = d
# 5. Count eligible patients with HbA1c (4548-4, %) > 5.7 after first metformin.
matched = set()
with (folder / "observations.csv").open(encoding="utf-8", newline="") as f:
    for row in csv.DictReader(f):
        pid = row["PATIENT"]
        if pid in eligible and row["CODE"] == "4548-4" and row["UNITS"] == "%" and parse_date(row["DATE"]) > eligible[pid]:
            try:
                if float(row["VALUE"]) > 5.7:
                    matched.add(pid)
            except ValueError:
                pass
# 6. Print only the final count.
print(len(matched))
