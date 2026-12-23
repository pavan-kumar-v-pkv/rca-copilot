# ADR-0003: One recorded-incident format for every source

Status: accepted (23-12-2026)

## Context
Live telemetry disappears: `make down` wipes Prometheus. Benchmarks (RCAEval, OpenRCA) are files, not live systems. Every later phase needs the same input whatever the source.

## Decision
- One folder per incident: `data/recorded/<incident_id>/` with `incident.json` (an `IncidentRecord`, defined in `src/rca_copilot/ingest/record.py`) plus one file per signal, starting with `metrics.parquet` (columns: timestamp, service, metric, value).
- All times are timezone-aware; native times are refused.
- The label keeps both our common `fault_type` and the source's `raw_fault`.
- Invalid incidents are kept with `valid=false` and a note, never deleted.
- Sources: synthetic (OTel Demo 3.2.0) and RCAEval RE2-OB first (MIT licence). OpenRCA is deferred: its telemetry needs ~80GB of disk and ~32 GB of RAM.

## Consequences
- Converters run once per source; detectors, evals and MCP tools only read this format.
- RCAEval fault types (disk, delay, loss, socket, code faults) will extend `FaultType`.
