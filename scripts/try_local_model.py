"""
Quick local-model trial for ADR-002 (not part of the main RCA Copilot app).

Sends one hand-written incident to a local Ollama model, asks
for a structured triage answer, and reports whether the JSON was valid,
correct, and how fast.

Usage:
    uv run python scripts/try_local_model.py qwen3.5:4b
    uv run python scripts/try_local_model.py qwen3.5b:2b --no-schema # diagnose loops
"""

import argparse
import json
import sys
import time
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ValidationError

from rca_copilot.config import get_settings

MAX_TOKENS = 256


class Triage(BaseModel):
    """The small answer we want back: which service broke, and how."""

    service: str
    # Literal becomes an enum in the JSON schema, so the model can only pick one of these.
    fault_type: Literal[
        "cpu_saturation", "memory_leak", "network_latency", "bad_deploy", "dependency_down"
    ]
    confidence: float


# A tiny fake evidence bindle.
# The right answer is paymentservice / cpu_saturation.
INCIDENT = """Alert: checkout p99 latency 4.1s (threshold 2s) from 10:02 to 10:15.
paymentservice: CPU 98% (baseline 22%), p99 latency 3.8s (baseline 120ms).
checkoutservice: errors 0.4% (baseline 0.3%), most time spent waiting on paymentservice.
cartservice, currencyservice: no change."""

PROMPT = (
    "You are an on-call SRE. From the evidence below, name the root-cause service, "
    "its fault type, and your confidence from 0 to 1. Reply with JSON only, with keys "
    "'service', 'fault_type', and 'confidence':\n\n" + INCIDENT
)


def build_request(model: str, use_schema: bool) -> dict[str, Any]:
    """Build the /api/chat request body."""
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT}],
        # Stream token as they are generated, so we can watch progress live.
        "stream": True,
        "think": False,
        "options": {
            "temperature": 0,
            "num_predict": MAX_TOKENS,
        },
    }
    if use_schema:
        body["format"] = Triage.model_json_schema()
    return body


def ask_once(model: str, base_url: str, use_schema: bool) -> None:
    """Send the prompt once, then print validity, correctness and latency."""
    started = time.perf_counter()
    parts: list[str] = []
    final: dict[str, Any] = {}

    with httpx.stream(
        "POST",
        f"{base_url}/api/chat",
        json=build_request(model, use_schema),
        timeout=120,
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            token: str = chunk.get("message", {}).get("content", "")
            parts.append(token)
            # Echo tokens live, so a loop or ramble is visible immediately.
            print(token, end="", flush=True)
            if chunk.get("done"):
                final = chunk  # the last chunk carries timing and token counts
    print()

    elapsed = time.perf_counter() - started
    content = "".join(parts)
    # ollama reports durations in nanoseconds; eval_* convers the generated token only
    tokens = int(final.get("eval_count", 0))
    gen_seconds = int(final.get("eval_duration", 0)) / 1e9
    speed = tokens / gen_seconds if gen_seconds else 0.0
    stats = f"{elapsed:.1f}s total, {tokens} tokens, {speed:.1f} tok/s"
    if tokens >= MAX_TOKENS:
        stats += " (hit MAX_TOKENS: the model was looping or rambling)"

    # Never trust the model: validate the JSON against our schema.
    try:
        triage = Triage.model_validate_json(content)
    except ValidationError as err:
        print(f"-> {model}: INVALID output ({stats})\n{err}")
        return
    correct = triage.service == "paymentservice" and triage.fault_type == "cpu_saturation"
    print(f"-> {model}: correct={correct} ({stats}) {triage}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Try a local Ollama model on one incident.")
    parser.add_argument("model", help="Ollama model tag, e.g. qwen3.5:2b")
    parser.add_argument(
        "--no-schema",
        action="store_true",
        help="don't constrain output with the JSON schema (to test if the schema causes loops)",
    )
    args = parser.parse_args()
    base_url = get_settings().ollama_base_url

    # Run twice: the first call includes loading the model into memory,
    # the second shows the speed you'd actually get in use.
    for attempt in ("cold", "warm"):
        print(f"[{attempt}] ", end="")
        try:
            ask_once(args.model, base_url, use_schema=not args.no_schema)
        except httpx.HTTPError as err:
            sys.exit(f"\nrequest failed: {err!r} (is `ollama serve` running?)")


if __name__ == "__main__":
    main()
