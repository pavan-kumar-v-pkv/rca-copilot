# ADR-001: Why RCA Copilot, for whom, and what "done" means

- Status: accepted
- Date: 12-12-2026

## Context
On-call engineers spend hours jumping between dashboards, logs and runbooks to answer "what broke and why". I want one project that teaches every applied-AI skill (evals, RAG, agents, fine-tuning, safety, observability) for a real reason.

## Decision
Build an assistant that, when an alert fires, gathers metrics, logs and traces, return the top 3 likely root cause with cited evidence, and draft a fix that a human must approve. Target user: an on-call SRE at a 20-200 engineer company.

## What "done" means
- A stranger can clone the repo and see a diagnosis in under 15 minutes (`make demo`).
- Benchmark (RCAEval/OpenRCA) scores are the headline;
synthetic scores are reported separately.
- Every claim in the write-up is backed by a scorecard row produced in CI

## Consequences
- Runs on public demo systems and datasets only; no real employer code or data.
- Laptop has 8 GB RAM: one heavy stack at a time, incidents recorded to disk.
- No automatic remediation, ever, without human approval.
