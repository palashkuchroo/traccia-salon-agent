"""
A small booking agent for a salon, traced with Traccia.

A customer sends a message like "can I get a haircut tomorrow at 5?".
The agent uses four tools to answer: list the services, check free slots,
book a slot, or hand the chat to a human.

Every LLM call and every tool call shows up as a span in the trace.
"""

import json
import os
import sys
from datetime import date, timedelta

from dotenv import load_dotenv
from openai import OpenAI
from traccia import init, observe, span
from traccia.guardrails import guardrail_span

load_dotenv()

# Traces go to traces.jsonl, and to the Traccia dashboard when TRACCIA_API_KEY is set.
# On Vercel only /tmp can be written to, so the file goes there.
ON_VERCEL = bool(os.getenv("VERCEL"))
init(
    use_otlp=bool(os.getenv("TRACCIA_API_KEY")),
    enable_file_exporter=True,
    file_exporter_path="/tmp/traces.jsonl" if ON_VERCEL else "traces.jsonl",
    enable_metrics=False,
    agent_name="salon-booking-agent",
)

# Works with OpenAI, or any OpenAI-compatible API such as Groq.
client = OpenAI(base_url=os.getenv("LLM_BASE_URL") or None)
MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
MAX_STEPS = 6  # stop the agent if it keeps calling tools without answering


# ---------------------------------------------------------------- shop data

SERVICES = {
    "haircut": {"price": 400, "minutes": 30},
    "hair spa": {"price": 1200, "minutes": 60},
    "beard trim": {"price": 200, "minutes": 15},
    "facial": {"price": 900, "minutes": 45},
}
OPEN_TIMES = ["11:00", "12:00", "13:00", "15:00", "16:00", "17:00", "18:00"]

tomorrow = (date.today() + timedelta(days=1)).isoformat()
bookings = {
    # some slots are already taken, so the agent has to check
    (tomorrow, "17:00"): "Rohit",
    (tomorrow, "18:00"): "Simran",
}


# ---------------------------------------------------------------- tools

@observe(as_type="tool")
def list_services():
    return SERVICES


@observe(as_type="tool")
def check_slots(day):
    free = [t for t in OPEN_TIMES if (day, t) not in bookings]
    return {"date": day, "free": free}


@observe(as_type="tool")
def book_slot(name, service, day, time):
    if service.lower() not in SERVICES:
        return {"ok": False, "error": f"unknown service '{service}'"}
    if time not in OPEN_TIMES:
        return {"ok": False, "error": f"we are not open at {time}"}
    if (day, time) in bookings:
        return {"ok": False, "error": f"{time} on {day} is already booked"}
    bookings[(day, time)] = name
    return {"ok": True, "booking_id": f"GS-{len(bookings):03d}", "service": service, "date": day, "time": time}


@observe(as_type="tool")
def handoff_to_human(reason):
    return {"ok": True, "message": "A team member will reply within 2 hours.", "reason": reason}


TOOLS = {
    "list_services": list_services,
    "check_slots": check_slots,
    "book_slot": book_slot,
    "handoff_to_human": handoff_to_human,
}

TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "list_services",
        "description": "List all services with price in rupees and duration in minutes.",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "check_slots",
        "description": "Get the free time slots for a date.",
        "parameters": {"type": "object", "properties": {
            "day": {"type": "string", "description": "Date as YYYY-MM-DD"},
        }, "required": ["day"]},
    }},
    {"type": "function", "function": {
        "name": "book_slot",
        "description": "Book a service for a customer. Only call this after the customer gave their name.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"},
            "service": {"type": "string"},
            "day": {"type": "string", "description": "Date as YYYY-MM-DD"},
            "time": {"type": "string", "description": "Time as HH:MM, 24 hour"},
        }, "required": ["name", "service", "day", "time"]},
    }},
    {"type": "function", "function": {
        "name": "handoff_to_human",
        "description": "Pass the chat to a human for complaints, refunds or anything the tools can't do.",
        "parameters": {"type": "object", "properties": {
            "reason": {"type": "string"},
        }, "required": ["reason"]},
    }},
]

SYSTEM = (
    "You are the front desk of Glow Salon in Gurugram. Today is {today}. "
    "Answer in two or three short sentences. Use the tools for prices and free slots, "
    "never guess them. If a slot is taken, offer the closest free times. "
    "Only book when you have the customer's name, the service, the date and the time."
)


# ---------------------------------------------------------------- guardrail

def booking_allowed(tool_name, args, customer_message):
    """The model must not make up a name. Only book for a name the customer typed."""
    with guardrail_span("booking_needs_real_name", category="tool_permission", enforcement_mode="block") as g:
        name = str(args.get("name", "")).strip().lower()
        blocked = tool_name == "book_slot" and (not name or name not in customer_message.lower())
        g.set_attribute("guardrail.triggered", blocked)
        if tool_name == "book_slot":
            g.set_attribute("booking.name_from_model", name)
    return not blocked


# ---------------------------------------------------------------- agent loop

@observe(name="salon_agent", skip_args=["history"])
def run_agent(message, history=None):
    # history: earlier turns of the same chat, as [{"role": "user"|"assistant", "content": "..."}]
    history = history or []
    messages = [{"role": "system", "content": SYSTEM.format(today=date.today().isoformat())}]
    messages += history
    messages.append({"role": "user", "content": message})

    # the guardrail checks the name against everything the customer typed in this chat
    customer_text = " ".join([m["content"] for m in history if m["role"] == "user"] + [message])

    for step in range(1, MAX_STEPS + 1):
        with span("agent_step", {"agent.step": step}):
            resp = client.chat.completions.create(
                model=MODEL, messages=messages, tools=TOOL_SCHEMAS, temperature=0,
            )
            reply = resp.choices[0].message

            if not reply.tool_calls:
                return reply.content

            messages.append(reply)
            for call in reply.tool_calls:
                args = json.loads(call.function.arguments or "{}")
                if booking_allowed(call.function.name, args, customer_text):
                    result = TOOLS[call.function.name](**args)
                else:
                    result = {"ok": False, "error": "blocked: ask the customer for their name first"}
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result),
                })

    return "Sorry, I couldn't finish that. A team member will get back to you."


if __name__ == "__main__":
    question = " ".join(sys.argv[1:]) or "How much is a haircut, and is 5 pm tomorrow free?"
    print(run_agent(question))
