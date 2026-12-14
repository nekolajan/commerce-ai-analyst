"""Load the generated raw CSVs into BigQuery.

Every column lands as STRING, like a real raw landing zone: typing and cleaning happen
in dbt staging models, not at load time. Uses load jobs (free, works on the BigQuery
sandbox / free tier, no streaming inserts or DML).

Usage:
    gcloud auth application-default login          # once
    python scripts/load_bigquery.py --project YOUR_PROJECT_ID

Creates dataset `raw` with tables named <source>__<table>, e.g. raw.shopify__orders.
Ground truth (data/ground_truth) is never loaded.

Every table also gets `_loaded_at` (TIMESTAMP, UTC): when this script loaded the batch.
dbt source freshness reads it (models/staging/_sources.yml). It is the loader's clock, not
the source system's: shopify__orders keeps its own `_ingested_at` (webhook delivery time,
used to deduplicate E1). Re-running this script refreshes `_loaded_at`; without a re-run
the data turns stale after 24 h, which the demo shows on purpose.
"""
from __future__ import annotations

import argparse
import csv
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from google.cloud import bigquery


def with_loaded_at(src: Path, out, loaded_at: str) -> list[str]:
    """Copy a CSV to `out` with an extra `_loaded_at` column; return the source header."""
    with src.open(newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        writer = csv.writer(out)
        writer.writerow(header + ["_loaded_at"])
        for row in reader:
            writer.writerow(row + [loaded_at])
    return header


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True, help="GCP project ID (not the display name)")
    ap.add_argument("--dataset", default="raw")
    ap.add_argument("--location", default="EU")
    ap.add_argument("--data", default="data/raw")
    args = ap.parse_args()

    client = bigquery.Client(project=args.project)
    ds = bigquery.Dataset(f"{args.project}.{args.dataset}")
    ds.location = args.location
    client.create_dataset(ds, exists_ok=True)

    loaded_at = datetime.now(timezone.utc).isoformat(sep=" ", timespec="microseconds")
    files = sorted(Path(args.data).glob("*/*.csv"))
    if not files:
        raise SystemExit(f"No CSV files in {args.data}. Run: python generator/generate.py")
    for f in files:
        table = f"{f.parent.name}__{f.stem}".replace("-", "_")
        if table[0].isdigit():                        # BigQuery-friendly name for 3pl
            table = "tpl" + table[3:] if table.startswith("3pl") else "t_" + table
        job_config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.CSV,
            skip_leading_rows=1,
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
            allow_quoted_newlines=True,
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir) / f.name
            with tmp.open("w", newline="", encoding="utf-8") as out:
                header = with_loaded_at(f, out, loaded_at)
            job_config.schema = ([bigquery.SchemaField(col, "STRING") for col in header]
                                 + [bigquery.SchemaField("_loaded_at", "TIMESTAMP")])
            with tmp.open("rb") as fh:
                job = client.load_table_from_file(fh, f"{args.project}.{args.dataset}.{table}",
                                                  job_config=job_config)
            job.result()
        t = client.get_table(f"{args.project}.{args.dataset}.{table}")
        print(f"  {args.dataset}.{table:<32} {t.num_rows:>9,} rows")
    print(f"Done. _loaded_at = {loaded_at}")


if __name__ == "__main__":
    main()
