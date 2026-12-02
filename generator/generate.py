"""Generate the synthetic raw data and its ground truth.

Usage:
    python generator/generate.py                      # writes to ./data
    python generator/generate.py --out data --seed 7  # different but reproducible dataset

Output:
    data/raw/<source>/<table>.csv     raw exports, as a client would hand them over
    data/ground_truth/*.csv|json      correct answers and the anomaly log
                                      (never load these into the warehouse the agent can see)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import simulate  # noqa: E402
import truth  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(Path(__file__).parent / "config.yaml"))
    ap.add_argument("--out", default="data")
    ap.add_argument("--seed", type=int, default=None, help="override the seed in config.yaml")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text())
    if args.seed is not None:
        cfg["seed"] = args.seed
    t0 = time.time()
    w = simulate.run(cfg)

    out = Path(args.out)
    raw = out / "raw"
    for name, df in w.sources.items():
        p = raw / f"{name}.csv"
        p.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(p, index=False)

    gt = out / "ground_truth"
    gt.mkdir(parents=True, exist_ok=True)
    daily = truth.daily_facts(w)
    monthly = truth.monthly_by_channel(daily)
    truth.log_derived_anomalies(w, monthly)
    daily.assign(date=daily["date"].dt.date).round(2).to_csv(gt / "daily_by_channel.csv", index=False)
    monthly.to_csv(gt / "monthly_by_channel.csv", index=False)
    truth.ads_platform_monthly(w).to_csv(gt / "ads_platform_monthly.csv", index=False)
    (gt / "summary.json").write_text(json.dumps(truth.summary(monthly), indent=2))
    order = sorted(w.anomalies)
    (gt / "anomalies.json").write_text(json.dumps({k: w.anomalies[k] for k in order}, indent=2, default=str))

    print(f"Generated {cfg['company']['name']} data ({cfg['start_date']} .. {cfg['end_date']}, seed {cfg['seed']}) "
          f"in {time.time() - t0:.0f}s")
    for name, df in sorted(w.sources.items()):
        print(f"  raw/{name}.csv  {len(df):>8,} rows")
    s = truth.summary(monthly)["all_channels"]
    print(f"  net revenue ${s['net_revenue']:,.0f} | CM3 ${s['cm3']:,.0f} | anomalies: {', '.join(order)}")


if __name__ == "__main__":
    main()
