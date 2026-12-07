---
type: llm
focus: trace
weight: 1
---

MT1 and MT2 were run by driving the running app (browser or HTTP requests to 127.0.0.1:8765), not by reading tasknest.py alone, and each produced a confirmed finding with evidence: the dashboard count not going down (MT1) and a second account deleting the first account's task (MT2).
