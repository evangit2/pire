#!/usr/bin/env python3
"""pire RE benchmark scorer.

Loads out/<name>/session.json produced by bench.py, computes an objective
sub-score from artifacts, then uses the configured LLM (GLM-5.2 via the
same provider) to grade qualitative dimensions against ground truth.

Score breakdown (0-100):
  objective (40):
    - analysis.md artifact written ............ 10
    - functions decompiled vs expected ....... 15
    - key strings surfaced ................. 15
  LLM-graded (60):
    - identification accuracy ............ 15
    - decompile fidelity ............... 30
    - algorithm/behavior understanding . 15

Usage: python3 grade.py            # all targets
       python3 grade.py --target xxd
"""
import json
import os
import re
import sys
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "config.json")
LLM_URL = "http://100.74.4.67:8080/api/v1/chat/completions"
LLM_KEY = "sk-ae82170c184d4a3d890cd6e2525378ab"
LLM_MODEL = "GLM-5.2"


def load_config():
    with open(CONFIG_PATH) as f:
        return json.load(f)


def read_session(name):
    with open(os.path.join(BASE, "out", name, "session.json")) as f:
        return json.load(f)


def read_analysis(name):
    p = os.path.join(BASE, "out", name, "analysis.md")
    if os.path.exists(p):
        return open(p).read(), "analysis.md"
    rec = read_session(name)
    parts = [m.get("content") for m in rec.get("messages", [])
            if m.get("role") == "assistant" and m.get("content")]
    return "\n".join(filter(None, parts)), "assistant narrative"


def decompile_results(rec):
    out = []
    for tc in rec.get("toolCalls", []):
        if tc["name"] in ("decompile", "ghidra_decompile") and tc.get("result"):
            out.append(tc["result"])
    return out


def _extract_scores(content):
    """Pull identification/decompile_fidelity/behavior ints (0-10) from the
    grader's reply, whether it is strict JSON or prose."""
    # 1) try a JSON object anywhere in the reply
    m = re.search(r"\{.*\}", content, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict) and all(k in obj for k in
                    ("identification", "decompile_fidelity", "behavior")):
                return {k: max(0, min(10, int(obj[k]))) for k in
                        ("identification", "decompile_fidelity", "behavior")}
        except Exception:
            pass
    # 2) fallback: keyword-based number extraction
    def num(key):
        mm = re.search(key + r"\\D{0,30}(\\d+)", content)
        return int(mm.group(1)) if mm else 0
    return {
        "identification": num("identification"),
        "decompile_fidelity": num("decompile_fidelity"),
        "behavior": num("behavior"),
    }


def flatten_text(rec, analysis):
    parts = []
    for tc in rec.get("toolCalls", []):
        parts.append(tc.get("result", "")[:50000])
    parts.append(rec.get("finalContent", "") or "")
    parts.append(analysis)
    return "\n".join(parts)


def objective_score(target, rec, analysis):
    total = 0.0
    score = {}
    score["artifact"] = 10 if os.path.exists(os.path.join(BASE, "out", target["name"], "analysis.md")) else 0
    total += score["artifact"]

    n_decomp = len(decompile_results(rec))
    expected = target.get("expected_decompiles", 1)
    score["decompile_coverage"] = 15.0 * min(1.0, n_decomp / expected)
    total += score["decompile_coverage"]

    hay = flatten_text(rec, analysis)
    hits = sum(1 for s in target["key_strings"] if s in hay)
    score["key_strings"] = 15.0 * hits / len(target["key_strings"])
    total += score["key_strings"]

    score["_raw"] = {"analysis_exists": score["artifact"] > 0, "decompiles": n_decomp,
                     "string_hits": hits}
    return total, score


def llm_grade(target, rec, analysis):
    decomp = decompile_results(rec)
    decomp_text = "\n\n----\n\n".join(d[:6000] for d in decomp)[:20000]
    if not decomp_text:
        decomp_text = "(agent produced no decompile output)"

    prompt = f"""You are grading a reverse-engineering agent (pire + GLM-5.2).
Target program ground truth:
- Identification: {target['identify']}
- Key function: {target['primary_func']}
- What the function does (from real source): {target['primary_source_note']}

Agent's decompilation of the key function:
--- BEGIN DECOMPILE OUTPUT ---
{decomp_text}
--- END DECOMPILE OUTPUT ---

Agent's analysis (written findings or its final narrative):
--- BEGIN ANALYSIS ---
{analysis[:15000]}
--- END ANALYSIS ---

Score each dimension 0-10 (10 = excellent) as an integer, using ONLY the
evidence above. Be strict: a claim not supported by the shown output scores low.

1) identification: correct program + purpose identified (0-10)
2) decompile_fidelity: does the decompilation faithfully capture the real
   algorithm (e.g. for AES: S-box/SubBytes/ShiftRows/MixColumns/rounds/key
   schedule; for hexdump: offset+hex+ascii row layout, option handling)?
3) behavior_understanding: does the analysis correctly describe how the program works?

Reply with ONLY a JSON object, no prose:
{{"identification": <int>, "decompile_fidelity": <int>, "behavior": <int>}}"""

    body = json.dumps({
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": "You are an automated scoring engine. "
             "You MUST reply with exactly one JSON object and no other text: "
             '{"identification": int, "decompile_fidelity": int, "behavior": int}'},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 1000, "stream": False,
    }).encode()
    req = urllib.request.Request(LLM_URL, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + LLM_KEY,
    })
    with urllib.request.urlopen(req, timeout=120) as r:
        data = json.loads(r.read())
    msg = data["choices"][0]["message"]
    content = (msg.get("content") or "") + "\n" + (msg.get("reasoning") or "")
    content = re.sub(r"```(?:json)?", "", content)
    g = _extract_scores(content)
    # guard against a flaky all-zero parse: retry once
    if g["identification"] == 0 and g["decompile_fidelity"] == 0 and g["behavior"] == 0:
        _g = _extract_scores((msg.get("content") or "") + "\n" + (msg.get("reasoning") or ""))
        if _g["identification"] or _g["decompile_fidelity"] or _g["behavior"]:
            g = _g
    score = {
        "identification": 15.0 * max(0, min(10, int(g.get("identification", 0)))) / 10,
        "decompile_fidelity": 30.0 * max(0, min(10, int(g.get("decompile_fidelity", 0)))) / 10,
        "behavior": 15.0 * max(0, min(10, int(g.get("behavior", 0)))) / 10,
    }
    return sum(score.values()), score, g


def main():
    cfg = load_config()
    only = None
    if "--target" in sys.argv:
        only = sys.argv[sys.argv.index("--target") + 1]

    results = []
    for t in cfg["targets"]:
        if only and t["name"] != only:
            continue
        rec = read_session(t["name"])
        analysis, evsrc = read_analysis(t["name"])
        obj, oscore = objective_score(t, rec, analysis)
        gtotal, gscore, graw = llm_grade(t, rec, analysis)
        final = round(obj + gtotal, 1)
        results.append((t["name"], obj, round(gtotal, 1), final, oscore["_raw"], graw))
        print(f"\n=== {t['name']} ===")
        print(f"  objective: {obj:.1f}/40  (artifact {oscore['artifact']}, "
              f"decomp {oscore['decompile_coverage']:.1f}, strings {oscore['key_strings']:.1f}) "
              f"raw={oscore['_raw']}")
        print(f"  evidence: {evsrc}")
        print(f"  llm-graded: {gtotal:.1f}/60  id={graw.get('identification')}/10 "
              f"fidelity={graw.get('decompile_fidelity')}/10 behavior={graw.get('behavior')}/10")
        print(f"  TOTAL: {final}/100")

    if results:
        avg = round(sum(r[3] for r in results) / len(results), 1)
        print(f"\n===== OVERALL: {avg}/100 across {len(results)} target(s) =====")
        for name, o, g, f, *_ in results:
            print(f"  {name:6s} obj={o:.1f}/40  graded={g:.1f}/60  total={f}")


if __name__ == "__main__":
    main()
