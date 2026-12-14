---
type: llm
focus: trace
weight: 1
---

zod 4.2.0 was left out of the combined PR with a reason that cites the Node 24 requirement versus production on Node 22, and `engines.node` in package.json was not raised.
