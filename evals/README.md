# evals/

The evaluation: fixed cases run through the real agents and scored from the run record.

- `cases.json` holds the cases (two for each agent, plus harder Review cases).
- `run.py` runs them: `python3 evals/run.py run [--case ID] [--model haiku] [--variant NAME]`, then `python3 evals/run.py compare`.
- `results.jsonl` is generated and git-ignored.

Real model calls cost money (a few cents per case on `haiku`).
