"""
The chat logic shared by the local server (server.py) and the Vercel function (api/index.py).

It keeps no state between requests: the browser holds the chat history and the
bookings, and sends both with every message. So each visitor gets their own salon,
and it works on serverless hosts where memory is wiped between calls.
"""

import threading

from traccia import force_flush

import agent

START_BOOKINGS = [{"date": d, "time": t, "name": n} for (d, t), n in agent.bookings.items()]
lock = threading.Lock()  # agent.bookings is one shared dict, so one chat at a time per process


def clean_bookings(rows):
    out = []
    for b in rows[:50]:
        try:
            out.append({"date": str(b["date"])[:10], "time": str(b["time"])[:5], "name": str(b["name"])[:40]})
        except (KeyError, TypeError):
            continue
    return out


def info():
    return {"services": agent.SERVICES, "bookings": START_BOOKINGS}


def chat(data):
    """data = {"message": str, "history": [...], "bookings": [...]}. Returns (status, body)."""
    try:
        message = str(data.get("message", "")).strip()[:1000]
        history = [
            {"role": m["role"], "content": str(m["content"])[:2000]}
            for m in (data.get("history") or [])[-12:]
            if m.get("role") in ("user", "assistant")
        ]
        bookings = clean_bookings(data.get("bookings") or START_BOOKINGS)
    except (AttributeError, KeyError, TypeError):
        return 400, {"error": "bad request"}
    if not message:
        return 400, {"error": "empty message"}

    with lock:
        agent.bookings.clear()
        agent.bookings.update({(b["date"], b["time"]): b["name"] for b in bookings})
        try:
            reply = agent.run_agent(message, history)
        except Exception as e:  # show the error in the chat instead of a blank 500
            return 502, {"error": f"{type(e).__name__}: {e}"}
        finally:
            force_flush()
        rows = [{"date": d, "time": t, "name": n} for (d, t), n in agent.bookings.items()]

    return 200, {"reply": reply, "bookings": sorted(rows, key=lambda r: (r["date"], r["time"]))}
