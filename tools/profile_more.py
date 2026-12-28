"""Check mixed units, blank units and drug names."""
import pathlib
import sys

import duckdb

folder = pathlib.Path(sys.argv[1])
db = duckdb.connect()
for name in ["medications", "observations"]:
    db.read_csv(str(folder / f"{name}.csv"), header=True, all_varchar=True).create(name)


def show(title: str, sql: str) -> None:
    print(f"\n== {title} ==")
    for row in db.execute(sql).fetchall():
        print(" | ".join("(blank)" if v is None else str(v) for v in row))


show("mixed units: code | name | unit | rows | min | median | max", """
    SELECT CODE, any_value(DESCRIPTION), UNITS, count(*),
           min(TRY_CAST(VALUE AS DOUBLE)), median(TRY_CAST(VALUE AS DOUBLE)),
           max(TRY_CAST(VALUE AS DOUBLE))
    FROM observations
    WHERE CODE IN ('10834-0', '1742-6', '1920-8', '33914-3', '6768-6')
    GROUP BY CODE, UNITS ORDER BY CODE, UNITS""")

show("blank units: type | rows | non-numeric values", """
    SELECT TYPE, count(*), count(*) FILTER (WHERE TRY_CAST(VALUE AS DOUBLE) IS NULL)
    FROM observations WHERE UNITS IS NULL GROUP BY TYPE""")

show("drug names: code | name | rows", """
    SELECT CODE, DESCRIPTION, count(*) FROM medications
    GROUP BY CODE, DESCRIPTION ORDER BY DESCRIPTION""")