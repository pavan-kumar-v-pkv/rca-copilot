"""
Score the metric-anomaly baseline on every recorded incident.

For each valid incident it ranks services with deted.metric_anomalies (using the fault
start as the alert time) and checks where the root-cause service lands"
"top-1" = ranked first, "top=3" = anywhere on the first three.

Usage (no demo needed):
uv run python scripts/rank_baseline.py
"""

import pandas as pd

from rca_copilot.config import get_settings
from rca_copilot.detect.metric_anomalies import rank_services, score_metrics
from rca_copilot.ingest.record import load_record, record_dir


def main() -> None:
    """
    Rank every valid incident, print each result, then a summary per source.
    """
    root = get_settings().recorded_dir
    # position is a dict: source name -> list of ranks of the true service, e.g.
    #   {"synthetic": [1, 3, 15, ...], "rcaeval": [1, 1, 2, ...]} (99 = not ranked)
    positions: dict[str, list[int]] = {}
    for folder in sorted(root.iterdir()):
        record = load_record(root, folder.name)
        if not record.valid:
            continue
        frame = pd.read_parquet(record_dir(root, record.incident_id) / "metrics.parquet")
        ranking = rank_services(score_metrics(frame, record.fault_start))
        truth = record.root_cause.service
        position = ranking.index(truth) + 1 if truth in ranking else 99
        positions.setdefault(record.source, []).append(position)
        print(
            f"{record.incident_id:12} {record.root_cause.fault_type:18} {truth:22} "
            f"rank {position:2} top 3: {', '.join(ranking[:3])}"
        )

    print()
    for source, ranks in positions.items():
        top1 = sum(rank == 1 for rank in ranks)
        top3 = sum(rank <= 3 for rank in ranks)
        print(f"{source:10} {len(ranks):3} incidents  top-1 {top1:3}  top-3 {top3:3}")


if __name__ == "__main__":
    main()
