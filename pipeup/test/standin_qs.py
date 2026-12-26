#!/usr/bin/env python3
"""A stand-in for Quickshell (`qs`) in tests: speaks Pipe Up's socket protocol without drawing anything.

Tests put a directory with an executable `qs` that runs this file first on PATH. What it does comes from a plan file
named by STANDIN_PLAN (JSON): {"mode": ..., "record": PATH, "answer_file": PATH}. Modes:
  accept    answer with the text in answer_file          cancel   answer cancel
  error     answer with an error message                 fail     exit 3 without connecting
  hang      never connect                                vanish   read the request, exit 0 without answering
  crash     read the request, then abort                 impostor a different process connects first, then accept
  wait      record every change until the caller is done, pressing the button when one appears
The record file receives this process's argv, environment, core-dump limit, the request, and what it saw."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import resource
import socket
import subprocess
import sys
import time

plan = json.loads(Path(os.environ["STANDIN_PLAN"]).read_text())
mode = plan["mode"]
record = {"argv": sys.argv, "env": dict(os.environ), "core_limit": resource.getrlimit(resource.RLIMIT_CORE)}


def save():
    Path(plan["record"]).write_text(json.dumps(record))


def read_line(sock):
    data = b""
    while not data.endswith(b"\n"):
        chunk = sock.recv(1 if mode == "wait" else 65536)
        if not chunk:
            break
        data += chunk
    return data


save()
if mode == "fail":
    sys.exit(3)
if mode == "hang":
    time.sleep(60)
    sys.exit(0)
path = os.environ["PIPEUP_SOCKET"]
if mode == "impostor":
    # Another process of the same user finds the socket first. The caller must refuse it: no request, just EOF.
    impostor = subprocess.run([sys.executable, "-c", (
        "import socket,sys\n"
        "s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.settimeout(5)\n"
        "print(len(s.recv(65536)))\n"), path], capture_output=True, text=True, timeout=10)
    record["impostor_received"] = impostor.stdout.strip()
sock = socket.socket(socket.AF_UNIX)
sock.connect(path)
request = json.loads(read_line(sock))
record["request"] = request
time.sleep(0.05)
record["socket_left"] = os.path.exists(path)
save()
if mode == "wait":
    record["changes"] = []
    while line := read_line(sock):
        record["changes"].append(json.loads(line))
        save()
        if record["changes"][-1].get("accept"):
            sock.sendall(b'{"answer": "accept"}\n')
    record["done"] = True
    save()
    sys.exit(0)
if mode == "vanish":
    sys.exit(0)
if mode == "crash":
    os.abort()
if mode == "cancel":
    answer = {"answer": "cancel"}
elif mode == "error":
    answer = {"answer": "error", "message": "The card could not be drawn here."}
else:
    answer = {"answer": "accept", "value": Path(plan["answer_file"]).read_text() if plan.get("answer_file") else ""}
sock.sendall((json.dumps(answer) + "\n").encode())
sock.close()
