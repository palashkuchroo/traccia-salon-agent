"""
Reads traces.jsonl and prints one line per agent run:
how many LLM calls and tool calls it made, tokens, cost and time.
"""

import json
import sys
from collections import defaultdict

path = sys.argv[1] if len(sys.argv) > 1 else "traces.jsonl"

spans = []
with open(path) as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        batch = json.loads(line)  # one export batch per line: {"resource":..., "scopeSpans": [...]}
        for scope in batch.get("scopeSpans", []):
            spans.extend(scope.get("spans", []))


def attr(s, key, default=None):
    return (s.get("attributes") or {}).get(key, default)


def ms(s):
    return (int(s["endTimeUnixNano"]) - int(s["startTimeUnixNano"])) / 1e6


by_trace = defaultdict(list)
for s in spans:
    by_trace[s.get("traceId")].append(s)

print(f"{'question':48} {'llm':>3} {'tools':>5} {'tokens':>6} {'cost $':>8} {'secs':>5}  tools used")
for trace_id, group in by_trace.items():
    root = next((s for s in group if s.get("name") == "salon_agent"), None)
    if root is None:
        continue
    llm = [s for s in group if attr(s, "span.type") == "llm" or attr(s, "llm.model") is not None]
    tools = [s for s in group if attr(s, "span.type") == "tool"]
    tokens = sum(int(attr(s, "llm.usage.total_tokens", 0) or 0) for s in llm)
    cost = sum(float(attr(s, "llm.cost.usd", 0) or 0) for s in llm)
    question = str(attr(root, "message", ""))[:47]
    names = ", ".join(s.get("name", "?") for s in sorted(tools, key=lambda s: int(s["startTimeUnixNano"])))
    print(f"{question:48} {len(llm):>3} {len(tools):>5} {tokens:>6} {cost:>8.5f} {ms(root)/1000:>5.1f}  {names}")
