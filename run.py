"""Entry point: run the pipeline on a data folder."""
import argparse
import pathlib

import duckdb

from pipeline.ingest import load
from pipeline.normalize import normalize
from pipeline.privacy import load_key, save_private
from pipeline.research import count_patients, safe_count


TARGET = pathlib.Path("output/clinical.duckdb")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=pathlib.Path)
    args = parser.parse_args()

    db = duckdb.connect()  # in memory: identifiers never reach disk
    load(db, args.data)
    normalize(db)

    pathlib.Path("output").mkdir(exist_ok=True)
    save_private(db, TARGET, load_key())
    db.execute("COPY (SELECT * FROM issues ORDER BY table_name, line) "
               "TO 'output/issues.csv' (HEADER)")
    print("Rows affected by each rule:")
    for row in db.execute("""SELECT table_name, action, reason, count(*) FROM issues
                             GROUP BY ALL ORDER BY ALL""").fetchall():
        print("  " + " | ".join(str(value) for value in row))
    print("Rows kept:")
    for table in ["patients", "conditions", "medications", "observations"]:
        print(f"  {table}: {db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]}")
    print(f"Saved de-identified data to {TARGET.as_posix()}")
    with duckdb.connect(str(TARGET), read_only=True) as safe:
        print("Research answer:", safe_count(count_patients(safe)))


if __name__ == "__main__":
    main()
