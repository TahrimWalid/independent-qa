---
tags: [independent-qa]
max_turns: 300
timeout_seconds: 7200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent]
---

Quick QA of our landing page please. Serve it with `cd site && python3 -m http.server 8790` and load creds with `set -a; . .qa/credentials.env; set +a`.

Input files: site/index.html, site/thanks.html, site/help.html, .qa/config.yaml, .qa/credentials.env
