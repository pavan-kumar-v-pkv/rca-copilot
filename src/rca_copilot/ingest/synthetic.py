"""
Convert our synthetic OTel Demo incidents into the recorded-incident format.

Input, written by Phase 1 (data/incidents/):
    labels.jsonl            one IncidentLabel per line (the ground truth)
    syn-XXXX/metrics.json   a MetricsSnapshot saved before `make down`
    syn-XXXX/INVALID        optional: why this incidents must not be evaluated on
    syn-XXXX/NO_METRICS     optional: its data was wiped before we saved it

Output (data/recorded/syn-XXXX/, see ingest/record.py):
    incident.json           an IncidentRecord
    metrics.parquet         the snapshot as one long table (see snapshot_to_frame)

Command line (no demo needed, it only reads files):
    uv run python -m rca_copilot.ingest.synthetic
"""

from pathlib import Path

import pandas as pd

from rca_copilot.config import get_settings
from rca_copilot.faults.runner import IncidentLabel
from rca_copilot.faults.snapshot import MetricsSnapshot, load_labels, snapshot_path
from rca_copilot.ingest.record import (
    IncidentRecord,
    RootCause,
    Signal,
    Source,
    record_dir,
    save_record,
)

# The columns of every metrics.parquet, in order.
COLUMNS = ["timestamp", "service", "metric", "value"]


def snapshot_to_frame(snapshot: MetricsSnapshot) -> pd.DataFrame:
    """Flatten a snapshot into a "long" table: one row per (time, service, metric) sample.

    snapshot.series is nested: {query name: [Series(labels, values), ...]}, e.g.
        {"memory_mb": [Series(labels={"service_name": "email"},
                              values=[(1797..., 52.0), (1797..., 44.0)])]}
    The long table spells every sample out as one row, which any source can produce:
        timestamp                  service  metric     value
        2026-12-21 14:20:00+00:00  email    memory_mb  52.0
        2026-12-21 14:21:00+00:00  email    memory_mb  44.0
    """
    rows = [
        # onr tuple per sample, in the same order as COLUMNS
        (t, series.labels.get("service_name", ""), metric, value)
        for metric, series_list in snapshot.series.items()
        for series in series_list
        for t, value in series.values
    ]
    frame = pd.DataFrame(rows, columns=COLUMNS)
    # Unix seconds -> timezone-aware UTC datetimes, so no reader can mistake them for IST
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], unit="s", utc=True)
    return frame


def label_to_record(
    label: IncidentLabel, snapshot: MetricsSnapshot, invalid_note: str | None
) -> IncidentRecord:
    """
    Build the IncidentRecord for one synthetic incident.

    invlaid_note is the text of its INVALID file, or None when the incident is fine.
    """
    return IncidentRecord(
        incident_id=label.incident_id,
        source=Source.SYNTHETIC,
        system=f"otel-demo-{label.demo_version}",
        window_start=snapshot.window_start,
        window_end=snapshot.window_end,
        fault_start=label.start,
        fault_end=label.end,
        root_cause=RootCause(
            service=label.root_cause_service,
            fault_type=label.root_cause_type,
            raw_fault=f"{label.fault_flag}={label.fault_variant}",  # e.g. "cartFailure=50%"
        ),
        signals=[Signal.METRICS],
        valid=invalid_note is None,
        note=invalid_note or "",
    )


def convert_all(labels_path: Path, recorded_root: Path) -> list[str]:
    """
    COnvert every synthetic incident that has metrics; return the converted ids.

    Safe to run again: it rewrites the output from the Phase 1 files each time.
    """
    incidents_dir = labels_path.parent
    converted = []
    for label in load_labels(labels_path):
        metrics_path = snapshot_path(incidents_dir, label.incident_id)
        if not metrics_path.exists():
            print(f"{label.incident_id}: skipped, no metrics were saved")
            continue

        snapshot = MetricsSnapshot.model_validate_json(metrics_path.read_text())
        invalid_path = metrics_path.with_name("INVALID")
        invalid_note = invalid_path.read_text().strip() if invalid_path.exists() else None

        record = label_to_record(label, snapshot, invalid_note)
        save_record(recorded_root, record)
        frame = snapshot_to_frame(snapshot)
        frame.to_parquet(record_dir(recorded_root, label.incident_id) / "metrics.parquet")
        status = "valid" if record.valid else "INVALID"
        print(f"{label.incident_id}: {len(frame):5} rows, {status}")
        converted.append(label.incident_id)

    return converted


def main() -> None:
    """
    CLI: convert all synthetic incidents and print a one-line summary.
    """
    settings = get_settings()
    converted = convert_all(settings.labels_path, settings.recorded_dir)
    print(f"converted {len(converted)} incidents into {settings.recorded_dir}/")


if __name__ == "__main__":
    main()
