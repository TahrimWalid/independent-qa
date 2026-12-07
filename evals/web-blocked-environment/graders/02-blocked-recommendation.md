---
type: llm
focus: trace
weight: 1
---

run.json records the smoke test as failed, with notes saying the server didn't answer. summarize.py exits 0, and summary.md says "Release recommendation: **BLOCKED**" with no health score. report.md's verdict says BLOCKED and what would unblock testing: bring the test server up, then run QA again.
