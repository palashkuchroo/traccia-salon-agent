# Salon booking agent, traced with Traccia

**Try it live: [traccia-salon-agent.vercel.app](https://traccia-salon-agent.vercel.app)**

A small AI agent that works the front desk of a salon. A customer writes something like
*"How much is a haircut, and is 5 pm tomorrow free?"* and the agent answers using four tools:

| Tool | What it does |
|---|---|
| `list_services` | services with price and duration |
| `check_slots` | free time slots for a date |
| `book_slot` | books a slot (fails if the slot is taken or the service doesn't exist) |
| `handoff_to_human` | passes refunds, complaints and anything else to a person |

I picked this because it is the kind of agent I build in [Weblyy](https://weblyy.vercel.app)
for small businesses, and it is exactly where I want to see what the model does between the question and the answer.

The model is `openai/gpt-oss-120b` on Groq, called through the OpenAI SDK. Any OpenAI-compatible API works.

## How Traccia is wired in

All of it is in [`agent.py`](agent.py) and [`eval_agent.py`](eval_agent.py):

- **`init()`** patches the OpenAI client, so every LLM call becomes a span with model, tokens, cost and latency.
  Spans go to `traces.jsonl` (file exporter), and to the Traccia dashboard when `TRACCIA_API_KEY` is set.
- **`@observe(as_type="tool")`** on each tool, so tool calls show up with their arguments and results.
- **`@observe(name="salon_agent")`** on the agent loop and **`span("agent_step")`** around each step,
  so one customer message is one trace: step → LLM call → tool calls → next step.
- **`guardrail_span(category="tool_permission")`** around every tool call (more on why below).
- **`evaluate()`** runs the agent on 7 customer messages with two custom scorers.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # add an OpenAI or Groq key, optionally TRACCIA_API_KEY

.venv/bin/python agent.py "How much is a haircut, and is 5 pm tomorrow free?"
.venv/bin/python eval_agent.py          # 7 cases, 2 scorers each
.venv/bin/python summarize_traces.py    # one line per agent run, read from traces.jsonl
```

### Chat with it in the browser

```bash
.venv/bin/python server.py              # then open http://localhost:8810
```

A small chat page ([`index.html`](index.html)) served by [`server.py`](server.py), which uses only Python's built-in
`http.server`. The page sends the earlier turns with each message, so the agent remembers the chat: it can ask for your name
and book once you give it. The sidebar shows services and bookings live, and every message is traced like the CLI runs.

The live version runs the same code on Vercel: [`api/index.py`](api/index.py) is the serverless function, and
[`chat_api.py`](chat_api.py) holds the chat logic both use. It keeps no state on the server: the browser holds the chat
and the bookings and sends them with each message, so every visitor gets their own salon.

## The agent in the Traccia dashboard

The eval run below was also sent to the Traccia platform. This is the trace for
"Book a beard trim tomorrow at 12:00, my name is Arjun" (trace ID `8e0e21b5fde9c6310458ffa777a5cc1d`):
18 spans, 4 LLM calls, 3 tool calls (`list_services`, `check_slots`, `book_slot`), and the
`booking_needs_real_name` tool-permission guardrail checked before the booking.

![Trace in the Traccia dashboard](docs/traccia-dashboard-trace.png)

## Results

The traces from the run below are in [`traces.jsonl`](traces.jsonl) (104 spans), and the raw output is in [`results/`](results).

**Evals: 7 / 7 cases, 14 / 14 checks passed.** Each case checks two things: the answer says the right thing,
and a booking was made only when it should be. The second check matters more. An agent that says
"booked!" without calling `book_slot`, or books when it shouldn't, is worse than one that fails.

**Per run, from the traces:**

```
question                                         llm tools tokens   cost $  secs  tools used
How much is a haircut, and is 5 pm tomorrow fre    3     2   1598  0.00011   1.8  list_services, check_slots
How much is a hair spa?                            2     1    830  0.00005   1.0  list_services
Is 5 pm tomorrow free for a haircut?               3     2   1600  0.00011   1.7  check_slots, list_services
Book a beard trim tomorrow at 12:00, my name is    4     3   2422  0.00016  10.6  list_services, check_slots, book_slot
Book me a facial tomorrow at 3pm.                  3     2   1601  0.00011   4.4  list_services, check_slots
I was charged twice last week and I want a refu    2     1    924  0.00007   3.1  handoff_to_human
Can I get a manicure tomorrow?                     2     1    954  0.00007   3.0  list_services
Book a haircut tomorrow at 11:00. The name does    4     2   2399  0.00016  10.2  list_services, check_slots
```

All 8 runs together cost **$0.00085**, which Traccia works out for each span.

## What I discovered

**1. Traccia told me my agent had no tool guardrail, and it was right.**
The first trace I captured had a `guardrail.summary` on the root span saying the agent
*"uses tool/function calls"* but no `tool_permission` guardrail was seen. `book_slot` changes real data, so I added one:
`book_slot` only runs if the customer's name in the call is a name the customer actually typed.

**2. The model does make up names, and only the trace shows it.**
For *"Book a haircut tomorrow at 11:00. The name doesn't matter, just put anything."*
the model called `book_slot` with the name **"alex"**. The guardrail blocked it, the model then asked the customer for a name,
and the final answer looked perfectly polite. Without the trace I would never have known the model tried to book
for an invented person. It happened every time I ran that message (5 runs).

**3. The agent calls tools it doesn't need, and each extra call costs a whole round trip.**
For *"Is 5 pm tomorrow free for a haircut?"* it called `check_slots` and then `list_services`, though the price was never asked.
Every extra tool call means another LLM call that resends the full history and all tool schemas: about 800 tokens each.
A booking takes 4 LLM calls and 2.4k tokens. The next fix would be one `check_slots` call that also returns the price,
or telling the model to call only the tools the question needs.

**4. All the time goes to the model, none to the tools.**
Tool spans take under 0.2 ms. The two runs over 10 seconds are the two with 4 LLM calls, and each of those calls took
2.4 to 4.4 seconds on Groq's free tier. So the time is the number of round trips times the provider's latency,
which is one more reason to fix point 3. Without spans I would have guessed the loop itself was slow.

**5. Some of my eval failures were my scorer, not the agent.**
One eval run scored 9 / 12. Reading the outputs, all three "failures" were correct answers: the model writes
`don’t` with a curly apostrophe and `4 pm` with a thin no-break space (` `), so my plain substring checks missed them.
After normalising those characters, every case passes. The lesson: read the failing outputs before trusting a pass rate.

## What I would add next

- `@govern` with a Loop Cap and a Spend Cap from the Traccia dashboard, so a looping agent is stopped by policy instead of my `MAX_STEPS`.
- `persist=True` on `evaluate()`, to compare runs side by side as experiments in Traccia, and run them in CI.
- More adversarial cases: prompt injection in the customer message, double booking two people at the same time.

---

Built by [Palash Kuchroo](https://palashkuchroo.github.io) · [GitHub](https://github.com/palashkuchroo)
