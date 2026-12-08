# evals/

The evaluation: fixed cases run through the real agents and scored from the run record.

- `cases.json` holds the cases (two for each agent, plus harder Review cases).
- `run.py` runs them: `python3 evals/run.py run [--case ID] [--model haiku] [--variant NAME]`, then `python3 evals/run.py compare`.
- `python3 evals/run.py gate [--repeat 3] [--model haiku] [--save-baseline]` runs every case several times and compares with `baseline.json` (exit 1 on a regression, 2 if the cost limit stopped it). `python3 evals/run.py baseline` shows the saved baseline.
- `baseline.json` is the saved reference (tracked in git); `results.jsonl` is generated and git-ignored.

Real model calls cost money (a few cents per case on `haiku`).
