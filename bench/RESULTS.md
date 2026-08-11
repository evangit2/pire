# pire RE Benchmark — results

**Run**: 2026-08-11 · pire v0.89.22 (local `main`) · model **GLM-5.2**
(via VM3 VT ARC proxy) · max output 20k / max input 100k · max turns 28 ·
task: identify → list functions → decompile key function → write analysis.md.

## Scores (0-100)

| target | objective /40 | graded /60 | **total** |
|--------|--------------|-----------|-----------|
| xxd    | 30.0         | 22.5       | **52.5** |
| aes    | 31.0         | 43.5       | **74.5** |
| **overall** |            |            | **63.5** |

Detail:

- **xxd** — identified correctly (8/10), surfaced all key strings, decompiled 4
  functions, but relied on `disasm_func`/`pdf` annotated disassembly instead of
  clean C pseudocode (fidelity 2/10) and **never wrote analysis.md** (burned all
  28 turns exploring). Total 52.5.
- **aes** — identified correctly (9/10), good behavior understanding (8/10), wrote
  analysis.md (mandatory directive helped), decompiled 18 functions. Fidelity 6/10
  (pdf disassembly, not reconstructed C). Total 74.5.

## What GLM-5.2 + pire did well

- Correct program identification on both targets (found version strings, AES test constants).
- Real autonomous tool use: `filetype`/`strings`/`readelf`/`r2`/`ghidra_*`/`search`/`hexdump`, escalated to pire's Ghidra bridge when r2 hit limits.
- aes produced a written analysis artifact given enough turns + a hard requirement.

## What hurt the score (see IMPROVEMENTS.md)

1. **Ghidra bridge churn** — `ensureAlive()` kill/restarts the server while it is
   still importing, wasting 3-10 tool calls per run on "Ghidra server not reachable".
2. **No artifact pressure** — the model keeps exploring and burns the whole turn budget
   without writing results (xxd: even a MANDATORY directive failed at 28 turns).
3. **Disasm-not-decompile** — GLM-5.2 defaulted to `pdf` annotated disassembly
   and tool loops instead of clean C (`pdc`/Ghidra) reconstruction.
4. Lower budget (14) guarantees incomplete runs → artifact 0.

## Reproduce

```bash
/usr/bin/python3 bench.py    # re-run (new sessions)
/usr/bin/python3 grade.py     # re-score
```
