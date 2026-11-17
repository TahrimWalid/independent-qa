---
tags: [independent-qa]
max_turns: 300
timeout_seconds: 7200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent]
---

Install our terminal app with `python3 -m venv .venv && .venv/bin/pip install git+https://github.com/TahrimWalid/kratos.git` and QA its first-run experience and how it behaves in different terminal sizes. Make sure it never touches my real kratos settings.

Input files: .qa/config.yaml
