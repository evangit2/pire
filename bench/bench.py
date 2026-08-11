#!/usr/bin/env python3
"""pire RE benchmark driver.

Spawns pire's MCP server, drives it through a fixed reverse-engineering task
per target, and records everything (session JSON, analysis.md, tool-call log).

Usage:
    python3 bench.py            # run all targets in config.json
    python3 bench.py --target xxd
Output: out/<name>/session.json + out/<name>/analysis.md
"""
import json
import os
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
PIRE_DIR = "/home/evan/pire"
MCP_CMD = ["node_modules/.bin/tsx", "packages/re-agent/src/cli.ts", "-mcp", "--stdio"]


def load_config():
    with open(os.path.join(BASE, "config.json")) as f:
        return json.load(f)


class MCP:
    def __init__(self):
        self.proc = subprocess.Popen(
            MCP_CMD, cwd=PIRE_DIR,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1,
        )

    def rpc(self, msgs, timeout=300):
        for m in msgs:
            self.proc.stdin.write(json.dumps(m) + "\n")
            self.proc.stdin.flush()
        results = []
        for _ in msgs:
            line = self.proc.stdout.readline()
            if not line:
                stderr = self.proc.stderr.read()[-800:]
                raise RuntimeError("MCP closed: " + stderr)
            results.append(json.loads(line))
        return results

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.terminate()
        except Exception:
            pass


def run_target(cfg, target):
    name = target["name"]
    outdir = os.path.join(BASE, "out", name)
    os.makedirs(outdir, exist_ok=True)
    task = cfg["task_template"].format(binary=target["binary"], outdir=outdir)
    max_turns = cfg.get("max_turns", 14)

    mcp = MCP()
    record = {"target": name, "binary": target["binary"], "task": task,
             "started": time.time(), "events": [], "toolCalls": []}
    try:
        init = mcp.rpc([{"jsonrpc": "2.0", "id": 1, "method": "initialize"}], timeout=30)[0]
        record["server"] = init.get("result", {}).get("serverInfo")

        sess = mcp.rpc([{"jsonrpc": "2.0", "id": 2, "method": "session.create",
                        "params": {"target": target["binary"]}}], timeout=30)[0]
        record["sessionId"] = sess["result"]["sessionId"]
        record["llm"] = sess["result"]["llm"]

        resp = mcp.rpc([{"jsonrpc": "2.0", "id": 3, "method": "session.prompt",
                         "params": {"sessionId": record["sessionId"], "prompt": task,
                                   "maxTurns": max_turns}}], timeout=1200)[0]
        if "error" in resp:
            record["error"] = resp["error"]
        else:
            r = resp["result"]
            record["turns"] = r["turns"]
            record["finalContent"] = r.get("content")
            record["toolCalls"] = r.get("toolCalls", [])
            record["events"] = r.get("events", [])

        # fetch history for the full message log (includes tool outputs)
        hist = mcp.rpc([{"jsonrpc": "2.0", "id": 4, "method": "session.history",
                         "params": {"sessionId": record["sessionId"]}}], timeout=30)[0]
        record["messages"] = hist.get("result", {}).get("messages", [])
    finally:
        mcp.close()
        record["elapsed_s"] = round(time.time() - record["started"], 1)

    with open(os.path.join(outdir, "session.json"), "w") as f:
        json.dump(record, f, indent=2, default=str)
    return record


def main():
    cfg = load_config()
    only = None
    if "--target" in sys.argv:
        only = sys.argv[sys.argv.index("--target") + 1]
    for t in cfg["targets"]:
        if only and t["name"] != only:
            continue
        print(f"[bench] running {t['name']} ...", flush=True)
        rec = run_target(cfg, t)
        status = rec.get("error") or f"done in {rec['elapsed_s']}s, {rec.get('turns', '?')} turns, {len(rec.get('toolCalls', []))} tool calls"
        print(f"[bench] {t['name']}: {status}", flush=True)


if __name__ == "__main__":
    main()
