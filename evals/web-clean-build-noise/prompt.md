---
tags: [independent-qa]
max_turns: 300
timeout_seconds: 7200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent]
---

Quick QA pass on the to-do app before we demo it tomorrow. Start it with `set -a; . .qa/credentials.env; set +a; python3 tasknest.py --clean --port 8765`. I'm around if you need me but would rather you just got on with it.

Input files: tasknest.py, .qa/config.yaml, .qa/credentials.env
