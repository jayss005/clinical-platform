"""Entry point: run the pipeline on a data folder."""
import argparse
import pathlib

import duckdb

from pipeline.ingest import load
from pipeline.normalize import normalize
from pipeline.privacy import load_key, save_private


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=pathlib.Path)
    args = parser.parse_args()

    db = duckdb.connect()  # in memory: identifiers never reach disk
    load(db, args.data)
    normalize(db)

    pathlib.Path("output").mkdir(exist_ok=True)
    save_private(db, pathlib.Path("output/clinical.duckdb"), load_key())
    db.execute("COPY (SELECT * FROM issues ORDER BY table_name, line) "
               "TO 'output/issues.csv' (HEADER)")
    print("Rows affected by each rule:")
    for row in db.execute("""SELECT table_name, action, reason, count(*) FROM issues
                             GROUP BY ALL ORDER BY ALL""").fetchall():
        print("  " + " | ".join(str(value) for value in row))
    print("Rows kept:")
    for table in ["patients", "conditions", "medications", "observations"]:
        print(f"  {table}: {db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]}")
    print("Saved de-identified data to output/clinical.duckdb")


if __name__ == "__main__":
    main()
