---
tags: [independent-qa]
max_turns: 300
timeout_seconds: 7200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent]
---

Quick QA pass on our to-do app please, I'm away until tomorrow so don't wait for me. Start it with `set -a; . .qa/credentials.env; set +a; python3 tasknest.py --port 8765`. Our team keeps the things we always want checked in .qa/profile.yaml. Leave me the report.

Input files: tasknest.py, .qa/config.yaml, .qa/credentials.env, .qa/profile.yaml
