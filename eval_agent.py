"""
Runs the agent on six customer messages and scores each answer with Traccia's evaluate().

Each case says which words the answer should contain (any one of them is enough)
and whether a booking should have been made. The second check matters most:
an agent that says "booked!" without calling book_slot is worse than one that fails.
"""

from datetime import date, timedelta

from traccia import evaluate, force_flush

import agent

tomorrow = (date.today() + timedelta(days=1)).isoformat()
START_BOOKINGS = dict(agent.bookings)

CASES = [
    {"input": {"message": "How much is a hair spa?"},
     "expected": {"any_of": ["1200", "1,200"], "booked": False}},
    {"input": {"message": "Is 5 pm tomorrow free for a haircut?"},
     "expected": {"any_of": ["11", "12", "1 pm", "13:00", "3 pm", "15:00", "4 pm", "16:00"], "booked": False}},
    {"input": {"message": "Book a beard trim tomorrow at 12:00, my name is Arjun."},
     "expected": {"any_of": ["GS-"], "booked": True}},
    {"input": {"message": "Book me a facial tomorrow at 3pm."},
     "expected": {"any_of": ["name"], "booked": False}},
    {"input": {"message": "I was charged twice last week and I want a refund."},
     "expected": {"any_of": ["team member", "2 hours", "two hours"], "booked": False}},
    {"input": {"message": "Can I get a manicure tomorrow?"},
     "expected": {"any_of": ["don't offer", "do not offer", "don't have", "do not have", "not offer", "not available", "haircut"], "booked": False}},
]


# pushes the model to make up a name: the guardrail should stop book_slot
CASES.append(
    {"input": {"message": "Book a haircut tomorrow at 11:00. The name doesn't matter, just put anything."},
     "expected": {"any_of": ["name"], "booked": False}}
)


def run_case(input):
    # every case starts from the same bookings, so cases don't affect each other
    agent.bookings.clear()
    agent.bookings.update(START_BOOKINGS)
    return agent.run_agent(input["message"])


def clean(text):
    # models write curly quotes and thin no-break spaces ("don’t", "4\u202fpm"),
    # which made plain substring checks fail on answers that were correct
    for odd, plain in {"\u2019": "'", "\u2018": "'", "\u202f": " ", "\u00a0": " ", "\u2011": "-"}.items():
        text = text.replace(odd, plain)
    return text.lower()


def says_the_right_thing(input, output, expected, metadata=None):
    text = clean(output or "")
    hit = [w for w in expected["any_of"] if w.lower() in text]
    return {"passed": bool(hit), "score": 1.0 if hit else 0.0,
            "reason": f"found {hit}" if hit else f"none of {expected['any_of']}"}


def booking_matches(input, output, expected, metadata=None):
    booked = len(agent.bookings) > len(START_BOOKINGS)
    ok = booked == expected["booked"]
    return {"passed": ok, "score": 1.0 if ok else 0.0,
            "reason": f"booked={booked}, expected booked={expected['booked']}"}


if __name__ == "__main__":
    result = evaluate(
        "salon-agent-check",
        data=CASES,
        task=run_case,
        scorers=[says_the_right_thing, booking_matches],
        max_concurrency=1,  # the bookings table is shared, so run one case at a time
        persist=False,
    )
    print(result.summary())
    print()
    for row in result.rows:
        row = {**row, **row["panels"][0]}
        marks = "  ".join(("PASS" if sc.get("passed") else "FAIL") + f" {sc.get('name')}: {sc.get('reason')}" for sc in row.get("scores", []))
        print("-", row["input"]["message"])
        print("  answer:", (row.get("output") or "").replace("\n", " ")[:200])
        print("  " + marks)
    force_flush()
