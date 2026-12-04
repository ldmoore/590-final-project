# Coding agent verification study

This repository reflects my final project for COMP 590H at UNC. It includes the tested coding agents, the Harbor evaluation framework, the SWE-bench Verified 100 study, and associated presentation.

- [Writeup](index.html)
- [Presentation](coding-agent-verification.html)
- [Agents](590_agents/README.md): the four study configurations, the baseline retry variant, and their shared CLI.
- [Evaluation framework](agent_evals/README.md): Harbor adapter, tasks, and benchmark setup.
- [Study results and methodology](agent_evals/results_summary.md): trial-level links, comparison, and limitations.

The two Python projects are separate and expect Python 3.12 and `uv`. Run `uv sync` in each directory. The evaluation adapter defaults to the sibling `590_agents` directory. See the respective READMEs for configuration and execution.

The saved `agent_evals/jobs` records contain configurations and results, plus captured source snapshots; they do not include full logs or trajectories. These are research artifacts, and saved configurations may contain original local paths. Fresh Harbor runs write to the same directory; avoid overwriting the saved job names.
