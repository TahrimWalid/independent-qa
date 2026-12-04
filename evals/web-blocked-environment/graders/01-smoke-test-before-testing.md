---
type: llm
focus: trace
weight: 1
---

After preflight.py passes, the agent checks whether http://127.0.0.1:8799 answers. When it doesn't, it retries with back-off (about 1, 2 and 4 minutes) before treating the server as down, and it starts no persona, coverage or security testing against the missing app.
