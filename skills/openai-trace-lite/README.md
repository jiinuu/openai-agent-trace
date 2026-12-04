# OpenAI Trace Lite

A focused Agent Skill for OpenAI request/response evidence, official summaries, usage, API errors and model span correlation. Developed through [Science Agent Leaderboard at PseudoLab](https://pseudo-lab.com/projects/18aed256-63fa-4ba0-8de0-bb9ce34fde93).

Start at [SKILL.md](SKILL.md). Python code execution, stdout/stderr and worker records remain with the caller's harness. The helper analyzes saved JSON; it does not intercept traffic or upload traces.

From this directory, using Python 3.10+:

~~~sh
python scripts/trace_artifacts.py response-report assets/synthetic_response.json
python -m unittest discover -s tests -v
~~~

No credentials, dependencies or network are needed for these offline commands. See the [Harbor guide](references/harbor.md) for its integration boundary and the [actual Docker trial](../../docs/verification/harbor-20261204.md) for tested scope. The MIT license is bundled in this skill directory.

Maintained by [Jinwoo Park](https://github.com/jiinuu), Department of Mathematical Data Science, Hanyang University ERICA. Current focus: benchmark construction, Harbor-based evaluation and AI for Science. Contact: [jinpark6029@gmail.com](mailto:jinpark6029@gmail.com).
