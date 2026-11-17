---
tags: [independent-qa]
max_turns: 300
timeout_seconds: 7200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent]
---

I'm heading out for the night. Can you QA our little to-do app properly while I'm away? Start it with `set -a; . .qa/credentials.env; set +a; python3 tasknest.py --port 8765` (it's in this folder) and test it like a brand new user would, plus everything else. Don't ask me questions, I won't be here. Leave me the report.

Input files: tasknest.py, .qa/config.yaml, .qa/credentials.env
