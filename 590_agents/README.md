# Lucasdmo coding agents

Standalone agent implementations used in the reviewer study. The four study configurations are:

- `lucasdmo_baseline`: the original task in the system prompt, without review.
- `lucasdmo_reviewer`: the baseline followed by the historical independent reviewer and an optional fix pass.
- `lucasdmo_makenomistakes`: an agent prompted to inspect and verify its work.
- `lucasdmo_combined`: the verification-prompt agent followed by an independent reviewer and optional repair pass.

The additional `lucasdmo_no_prompt` agent omits the system prompt entirely and was used for baseline exception replacements; it is different from the original baseline.

The original baseline and reviewer implementations come from historical commits associated with their runs; those runs did not capture immutable source snapshots, so exact provenance cannot be confirmed. See [results methodology](../agent_evals/results_summary.md).

Run `uv sync`, copy `.env.example` to `.env` and configure the model, then run:

```sh
uv run agents590 --list
uv run agents590 lucasdmo_combined --env-file .env -i "Your instruction"
```

The shared CLI accepts `-i` / `--instruction`, `--cwd`, and `--model`. Model calls require credentials and can incur costs. Run `make check` and `make test` for offline checks. The sibling `agent_evals` directory contains the Harbor adapter and benchmark.
