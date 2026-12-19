"""Explain what the local scheduler reports, without contacting a printer or changing a queue."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import words as w

READER = Path(__file__).resolve().parents[1] / "hardware/lib/print_status.py"


def intent(text):
    if not re.search(r"\b(printers?|printing|print|printouts?|print jobs?|print queue|paper jam|toner)\b", text):
        return None
    if re.search(r"\b(default|which printer|what printer|where.*(?:go|sent|going))\b", text):
        return "printer.default"
    if re.search(r"\b(jobs?|queue|stuck|printouts?|documents?|what happened)\b", text):
        return "printer.jobs"
    return "printer.status"


def read():
    # The instrument runs without site packages. Load Hardware's existing
    # pycups binding only in this short-lived, time-limited local worker.
    if os.getenv("HYPRBRO_NO_LIVE") == "1" or os.getenv("HYPRBRO_TEST_SANDBOX"):
        return None
    try:
        reply = subprocess.run([sys.executable, "-IB", str(READER)], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3, check=True)
        return json.loads(reply.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def state(queue):
    if queue["state"] == "Stopped":
        return w.QUEUE_STOPPED
    if queue["accepting"] is False:
        return w.QUEUE_CLOSED
    if queue["state"] == "Printing":
        return w.QUEUE_PRINTING
    if queue["state"] == "Ready" and queue["accepting"] is True:
        return w.QUEUE_READY
    return w.QUEUE_UNKNOWN


def guidance(queue):
    return w.PRINT_TIPS.get(queue["reason"]) or w.QUEUE_TIPS[state(queue)]


def queues(rows):
    labels = []
    for q in rows:
        facts = [q["name"], state(q)]
        if q["reason"] and q["reason"] != state(q):
            facts.append(q["reason"])
        labels.append(" · ".join(facts))
    return "\n".join(labels)


def answer(name, snapshot):
    result = dict(eyebrow=w.PRINTERS)
    if snapshot is None:
        return dict(result, title=w.PRINT_OFFLINE, body=w.PRINT_RETRY)
    rows, partial = snapshot["queues"], snapshot["incomplete"]
    if not rows:
        if partial:
            return dict(result, title=w.PRINT_UNKNOWN, body=w.PRINT_RETRY)
        return dict(result, title=w.PRINT_NONE, body=w.PRINT_SETUP)
    primary = next((row for row in rows if row["default"]), None)
    if name == "printer.default":
        if primary:
            title = w.PRINT_DEFAULT.format(name=primary["name"])
        else:
            title = w.PRINT_NO_DEFAULT if snapshot["defaultKnown"] else w.PRINT_DEFAULT_UNKNOWN
        result.update(title=title, body=w.PRINT_PICK, detail=queues(rows))
    elif name == "printer.jobs":
        active = [(q, job) for q in rows for job in q["jobs"]]
        if not active:
            result.update(title=w.PRINT_UNKNOWN if partial else w.PRINT_NO_JOB,
                          body=w.PRINT_RETRY if partial else w.PRINT_NO_JOB_HELP)
        else:
            lines = []
            for q, job in active:
                status = w.JOB_STATES[job["state"]]
                label = w.JOB_STATUS.format(number=job["number"], name=q["name"], state=status)
                facts = [reason for reason in (job["reason"], q["reason"]) if reason and reason != status]
                if facts:
                    label += " · " + " · ".join(dict.fromkeys(facts))
                lines.append(label)
            if len(lines) == 1:
                q, job = active[0]
                tip = w.PRINT_TIPS.get(job["reason"]) or w.PRINT_TIPS.get(q["reason"])
                result.update(title=lines[0], body=tip or w.JOB_TIPS[job["state"]])
            else:
                result.update(title=w.PRINT_COUNT.format(number=len(lines)), body=w.PRINT_LOOK,
                              detail="\n".join(lines))
    elif len(rows) == 1:
        q, = rows
        title = w.QUEUE_STATUS.format(name=q["name"], status=state(q))
        result.update(eyebrow=q["name"], title=q["reason"] or state(q), body=guidance(q),
                      spoken=title + (" " + q["reason"] if q["reason"] else ""))
        if q["reason"] and q["reason"] != state(q):
            result["detail"] = state(q)
    else:
        result.update(title=w.PRINT_SEVERAL, body=w.PRINT_LOOK, detail=queues(rows))
    if partial:
        result["body"] += " " + w.PRINT_PARTIAL
    return result
