# ADR-002: LLM models, routing and budget

- Status: accepted
- Date: 2026-12-13

## Context
Laptop: MacBook Air, 8 GB RAM. Docker and a local model cannot run at the same time
without swapping, so local inference happens with the Docker stack stopped.
I want free local iteration, with a hosted model for steps a small model handles badly.

## Trial (scripts/try_local_model.py, 1 hand-written incident, think=off, temperature 0)
| Model       | Size   | Warm latency | Speed       | Valid JSON | Correct |
|-------------|--------|--------------|-------------|------------|---------|
| qwen3.5:2b  | 3.1 GB | 4.5 s        | ~11.7 tok/s | yes        | yes     |
| qwen3.5:4b  | 4.0 GB | 6.0 s        | ~8.2 tok/s  | yes        | yes     |

Lesson: with thinking on (the default), the 2b model ran ~5 minutes without finishing.
Always set think=false and a num_predict cap for structured triage.

## Decision
- Primary (local): qwen3.5:2b via Ollama, for development and the triage step.
- Re-test qwen3.5:4b on the Phase 5 golden set; switch if it is clearly more accurate.
- Fallback (hosted): OpenAI or Anthropic (recommended: Anthropic), used when the local model fails,
  times out or returns invalid output, and as the "strong model" scorecard row.
- Budget: hosted spend capped at $5/month (recommended: 20), enforced by
  LLM_MONTHLY_BUDGET_USD in the gateway (Phase 6).

## Consequences
- One test case says nothing about accuracy; the golden set will decide 2b vs 4b.
- Phase 9 fine-tunes this same model family, so the triage model stays local and free.
- Every result records model tag, think setting and prompt version, so runs are comparable.
