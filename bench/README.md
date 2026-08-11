# pire RE Benchmark

Measures how well **pire + its configured model** (GLM-5.2) performs at
reverse-engineering real compiled binaries of open-source programs.

## How it works

1. **Targets** — small, real OSS programs are compiled from source
   (`build_targets` step) into stripped ELF binaries (realistic RE input).
   Ground truth (function list, purpose, algorithm, key constants) is kept per
   target in `config.json`, derived from the actual source.
2. **Drive** — `bench.py` spawns pire's MCP server (`pire -mcp --stdio`)
   and runs one fixed task per target via `session.prompt`: identify the program,
   enumerate functions, decompile the most important function, write `analysis.md`.
   Everything (tool calls, results, events, final content) is saved to
   `out/<target>/session.json`.
3. **Score** — `grade.py` produces a 0-100 score:
   - **Objective (40)** — measured from artifacts, no LLM:
     - analysis.md written: 10
     - functions decompiled vs expected per target: 15
     - key strings surfaced: 15
   - **LLM-graded (60)** — GLM-5.2 rates against ground-truth source:
     - identification accuracy: 15
     - decompile fidelity (vs the real algorithm): 30
     - algorithm/behavior understanding: 15

Overall = mean across targets.

## Usage

```bash
# run the benchmark
/usr/bin/python3 bench.py                # all targets
/usr/bin/python3 bench.py --target xxd  # one target

# score the results (needs the same LLM endpoint configured)
/usr/bin/python3 grade.py
```

## Configuration

`config.json` — task prompt template, per-target:
- `binary`: stripped target ELF to analyze
- `ground_truth_funcs` / `ground_truth_count`: from `nm` on an unstripped build
- `key_strings`: constants/strings the analysis should surface (from real source)
- `expected_decompiles`: how many functions the task asks to decompile
- `identify` / `primary_func` / `primary_source_note`: ground truth fed to the grader

## Targets

| name | source | type | size |
|------|--------|------|------|
| xxd  | ckormanyos/xxd (v1.2, MIT/Boost) | hex-dump utility | ~756 KB static |
| aes  | kokke/tiny-AES-c (public domain) | AES-128/192/256 ECB/CBC/CTR test | ~18 KB |

## Adding a target

1. Put compiled (stripped) + unstripped (`*.dbg`) binaries under `targets/`.
2. Add an entry to `config.json` with ground truth.
3. Run `bench.py --target <name>` then `grade.py --target <name>`.

## Caveats

- Same model that did the work also grades the qualitative portion (self-grading
  bias). Ground truth source is fed to the grader, so it checks factual
  correspondence rather than guessing — but an independent grader/labelled corpus
  would be stronger.
- Function-coverage is approximate for stripped binaries (count-based).
- Determinism: GLM-5.2 is non-deterministic; rerun for variance.
