"""Load the generated raw CSVs into BigQuery.

Every column lands as STRING, like a real raw landing zone: typing and cleaning happen
in dbt staging models, not at load time. Uses load jobs (free, works on the BigQuery
sandbox / free tier, no streaming inserts or DML).

Usage:
    gcloud auth application-default login          # once
    python scripts/load_bigquery.py --project YOUR_PROJECT_ID

Creates dataset `raw` with tables named <source>__<table>, e.g. raw.shopify__orders.
Ground truth (data/ground_truth) is never loaded.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

from google.cloud import bigquery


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

    files = sorted(Path(args.data).glob("*/*.csv"))
    if not files:
        raise SystemExit(f"No CSV files in {args.data}. Run: python generator/generate.py")
    for f in files:
        table = f"{f.parent.name}__{f.stem}".replace("-", "_")
        if table[0].isdigit():                        # BigQuery-friendly name for 3pl
            table = "tpl" + table[3:] if table.startswith("3pl") else "t_" + table
        with f.open(newline="") as fh:
            header = next(csv.reader(fh))
        job_config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.CSV,
            skip_leading_rows=1,
            schema=[bigquery.SchemaField(col, "STRING") for col in header],
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
            allow_quoted_newlines=True,
        )
        with f.open("rb") as fh:
            job = client.load_table_from_file(fh, f"{args.project}.{args.dataset}.{table}", job_config=job_config)
        job.result()
        t = client.get_table(f"{args.project}.{args.dataset}.{table}")
        print(f"  {args.dataset}.{table:<32} {t.num_rows:>9,} rows")
    print("Done.")


if __name__ == "__main__":
    main()
