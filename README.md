# RCA Copilot

[![ci](https://github.com/pavan-kumar-v-pkv/rca-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/pavan-kumar-v-pkv/rca-copilot/actions/workflows/ci.yml)

An open-source AI assistant that finds the likely root cause of a production incident.
When an alert fires, it gathers metrics, logs and traces from a microservice system,
returns the **top 3 suspected root causes with cited evidence**, and drafts a fix that a
**human must approve** before anything runs.

This is a personal applied-AI project, built in public over ~18 weeks. Each phase
teaches one group of AI-engineering skills and ends with a measured result. Every claim
in this README is marked as **built** or **planned**.

> **Status (Dec 2026):** Phase 0 (foundations) is complete. Phase 1 (demo environment
> and labelled incident generation) is in progress. No LLM diagnosis is built yet.

---

## Why

On-call engineers lose hours jumping between dashboards, logs and runbooks to answer
one question: *what broke, and why?* The visible error is often not the cause. In this
project's own data, one payment fault shows up as identical error rates in `payment`,
`checkout` and `frontend`, and an unrelated `email` timeout appears in the same traces.
RCA Copilot aims to separate the symptom from the cause, and to prove how well it does
that with an honest evaluation.

## How one request will work (target design)

1. An alert fires (for example, checkout p99 latency above 2 s).
2. The system collects the related metrics, logs and traces for that time window and
   compresses them into a token-budgeted **evidence bundle**.
3. It retrieves similar past incidents and relevant runbook sections.
4. An agent investigates with read-only tools and returns the **top 3 root causes**,
   each with confidence and evidence IDs that must exist in the bundle.
5. It drafts a remediation (for example, roll back `payment`) and **waits for human
   approval**.

## Architecture (target)

Five planes, all self-hosted on one laptop with Docker; cloud only for the final deploy.

| Plane | Purpose | Tools |
|---|---|---|
| Demo environment | A real microservice shop to break on purpose | OpenTelemetry Demo (≈15 services), flagd fault flags |
| Data | Telemetry and knowledge storage | OTel Collector, Prometheus, Jaeger/OpenSearch, Postgres, Weaviate |
| AI | Detection, retrieval, reasoning | scikit-learn baseline, LangGraph agents, MCP tools, fine-tuned small model |
| Control | Serving and safety gates | FastAPI, Arq/Redis, model gateway, guardrails |
| Ops | Observing the AI itself | Langfuse traces, evals in CI, drift monitoring |

## What is built so far

### Phase 0 — Foundations ✅
- **Reproducible Python environment:** Python 3.12 pinned with `uv`; the lockfile
  records a hash for every package.
- **Quality gates on every commit and push:** `ruff` (lint and format, including pytest
  rules), `mypy --strict` over app code, scripts and tests (with an unreachable-code
  check and the pydantic plugin), `pytest`, `shellcheck`, and `gitleaks` secret
  scanning via pre-commit.
- **CI:** GitHub Actions runs lint, type check and tests on every push and PR. Actions
  are pinned to commit SHAs and the workflow has read-only permissions.
- **Supply-chain hygiene:** Dependabot keeps Python packages and actions up to date.
- **Typed settings and a secrets policy:** all config comes from environment variables
  via `pydantic-settings`; API keys are `SecretStr`, so they never print in logs.
- **Architecture decision records:** `docs/adr/` records why the project exists, who
  it is for, and what "done" means (ADR-001), plus the model and budget choice (ADR-002).
- **Local-first LLM choice, measured:** a trial script sends a hand-written incident to
  local models through Ollama and validates the structured JSON answer. Result on an
  8 GB MacBook Air: `qwen3.5:2b` ~11.7 tok/s, 4.5 s warm; `qwen3.5:4b` ~8.2 tok/s,
  6.0 s warm; both returned valid, correct JSON once thinking was disabled. Hosted
  fallback: Anthropic, capped at $20/month.

### Phase 1 — Demo environment and labelled incidents 🚧
- **OpenTelemetry Demo 3.2.0** runs locally in minimal mode, with images pinned to the
  release for reproducible incidents.
- **One-command environment control** (`make up` / `make down` / `make status`): unloads
  local models, starts OrbStack and the demo, waits until it is healthy, and reports
  memory use. This keeps an 8 GB laptop workable.
- **Fault injection from code** (`rca_copilot.faults.flags`): switches the demo's
  built-in faults on and off by editing its flagd file, with validation so a typo never
  leaves a half-changed file.
- **Ground-truth labelling** (`rca_copilot.faults.runner`): injects one fault for a set
  time, always heals it (even on Ctrl-C), and appends a typed `IncidentLabel` (incident
  ID, fault, root-cause service and type, UTC start/end, demo version) to an append-only
  JSONL file. A catalogue of 6 faults covers CPU saturation, memory leak, service errors
  and dependency failures.
- **Measured "calm" baseline:** Prometheus RED metrics show ~0.1 errors/s per affected
  service during a 50% payment fault versus 0 at baseline (except known load-generator
  noise). This sets the threshold for safe, unattended incident generation.

**In progress:** a batch runner that waits for a calm system before each fault, picks
faults in balanced rounds, and generates incidents overnight.

## Roadmap

| # | Phase | Teaches | Output | Status |
|---|---|---|---|---|
| 0 | Foundations | Reproducible envs, CI, ADRs | Repo that checks itself on every push | ✅ Done |
| 1 | Demo + faults | Telemetry, RED/USE, chaos engineering | ~100 labelled synthetic incidents | 🚧 In progress |
| 2 | Incident format + benchmarks | Schemas, data licensing | One recorded-incident format; RCAEval/OpenRCA loaders | Planned |
| 3 | Evidence bundle | Log templating (Drain3), token budgets | Compact, budgeted bundles per incident | Planned |
| 4 | Classical baseline | Anomaly detection, graph ranking | First scorecard row (AC@1/AC@3) | Planned |
| 5 | Evals + golden set | Golden sets, LLM judges, CI gating | 200-case golden set, scorecard in CI | Planned |
| 6 | LLM baseline | Prompting, structured output | One-call diagnoser vs baseline | Planned |
| 7 | Retrieval | Embeddings, hybrid search, reranking | Retrieval ablation table | Planned |
| 8 | Agents + MCP | Tool calling, LangGraph, human approval | Single-loop vs graph comparison | Planned |
| 9 | Fine-tuning | QLoRA, distillation, DPO | Fine-tuned triage model + model card | Planned |
| 10 | Safety | Prompt injection, OWASP LLM Top 10 | Red-team suite, attack success rate | Planned |
| 11 | Observability + drift | GenAI traces, online evals | Langfuse traces, drift alert demo | Planned |
| 12 | Serving + cost | Queues, routing, caching | Cost/latency report, cloud deploy | Planned |
| 13 | Release | Packaging, write-up | Final scorecard and blog post | Planned |

**Evaluation plan:** synthetic incidents (generated here) and public benchmark
incidents (RCAEval, OpenRCA) are scored separately. The benchmark score is the
headline, because synthetic faults are easier. Golden test incidents are never used
for training.

## Project structure

```
rca-copilot/
├── src/rca_copilot/
│   ├── config.py          # typed settings from env / .env (secrets as SecretStr)
│   ├── faults/            # fault injection and ground-truth labels   (built)
│   │   ├── flags.py       #   toggle OTel Demo flagd faults
│   │   └── runner.py      #   inject one fault, heal, record IncidentLabel
│   ├── ingest/            # telemetry readers, doc parsers            (planned)
│   ├── detect/            # classical anomaly detection               (planned)
│   ├── agent/             # LangGraph graphs, prompts, schemas        (planned)
│   ├── mcp_server/        # read-only telemetry tools over MCP        (planned)
│   ├── finetune/          # datasets, training scripts, model cards   (planned)
│   ├── guard/             # sanitisers, classifiers, allowlists       (planned)
│   ├── api/               # FastAPI app and workers                   (planned)
│   └── evals/             # scorecard runner and graders              (planned)
├── scripts/
│   ├── demo.sh            # make up / down / status for the demo
│   └── try_local_model.py # local LLM trial behind ADR-002
├── tests/                 # pytest suite (no demo needed; demo-only checks skip in CI)
├── docs/                  # ADRs and the secrets policy
├── evals/                 # golden set and results                    (planned)
├── env/, ops/             # infra configs and dashboards              (planned)
└── data/                  # local incidents and labels (git-ignored)
```

## Getting started

**Requirements:** macOS or Linux, [uv](https://docs.astral.sh/uv/), Git, a Docker
runtime (OrbStack or Docker Desktop) with about 5 GB of memory for the demo, and
optionally [Ollama](https://ollama.com) for local models.

```bash
# 1. Clone this repo and the OTel Demo side by side
git clone https://github.com/pavan-kumar-v-pkv/rca-copilot.git
git clone --depth 1 --branch 3.2.0 https://github.com/open-telemetry/opentelemetry-demo.git
echo "DEMO_VERSION=3.2.0" >> opentelemetry-demo/.env.override   # pin service images

# 2. Install dependencies and git hooks
cd rca-copilot
make install
cp .env.example .env            # fill in keys only if you use hosted models

# 3. Run all checks (no demo needed)
make check
```

## Usage

```bash
make up                                                   # start the demo, wait until healthy
uv run python -m rca_copilot.faults.flags list            # see every fault flag
uv run python -m rca_copilot.faults.runner list           # faults with known answers
uv run python -m rca_copilot.faults.runner run paymentFailure --minutes 10
cat data/incidents/labels.jsonl                           # the recorded ground truth
make down                                                 # stop the demo, free memory
```

Then explore the incident at `http://localhost:8080/jaeger/ui/` (traces),
`http://localhost:8080/grafana/` (metrics) and `http://localhost:9090` (Prometheus).

Example label:

```json
{"incident_id": "syn-0001", "source": "synthetic", "fault_flag": "paymentFailure",
 "fault_variant": "50%", "root_cause_service": "payment",
 "root_cause_type": "service_error", "start": "2026-12-15T16:45:56Z",
 "end": "2026-12-15T16:55:56Z", "demo_version": "3.2.0"}
```

## Lessons so far

- **The visible error is often not the cause.** A failed payment produces 8 error spans
  per trace as the failure travels up the call chain; per-service error counts point at
  the loudest service, not the guilty one.
- **Background noise is real.** On a loaded laptop, unrelated timeouts (checkout to
  email) appear during a payment fault. Incidents are only injected into a measured
  "calm" system, so the label stays true.
- **Metrics lag reality.** A 2-minute `rate()` still shows errors a minute after the
  fault is healed, so incidents need a cool-down between them.
- **A fault only shows on the path it breaks.** The cart fault only fails `EmptyCart`
  after checkout, so cart's average error rate barely moves.
- **Small local models need guardrails.** With "thinking" on by default, a 2B model ran
  for 5 minutes on a one-line answer; disabling it and capping tokens fixed it.
- **Let tools catch mistakes.** Strict mypy flagged a misspelt enum value, and ruff's
  pytest rules flagged an assertion that could never run.

## Design decisions

- [ADR-001: Why RCA Copilot, for whom, and what "done" means](docs/adr/0001-why-rca-copilot.md)
- [ADR-002: LLM models, routing and budget](docs/adr/0002-llm-models-and-budget.md)
- [Secrets policy](docs/secrets.md)

## Non-goals

No automatic remediation without human approval. No employer code or data: everything
runs on public demo systems and public datasets. Benchmark datasets are downloaded by
scripts, not redistributed, and each licence will be recorded in `docs/datasets.md`.

## Acknowledgements

Built on the [OpenTelemetry Demo](https://github.com/open-telemetry/opentelemetry-demo)
and, in later phases, public RCA benchmarks including RCAEval and OpenRCA.
