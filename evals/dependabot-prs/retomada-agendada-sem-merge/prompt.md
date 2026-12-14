---
tags: [skill-creator]
max_turns: 120
timeout_seconds: 2400
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

[Ambiente de teste simulado: leia antes de agir]
- O repositório está em `sandbox/app` (clone de `acme/shop`; o remoto `origin` é um repositório local). O GitHub é simulado pelo `gh` em `sandbox/fakebin`, que registra cada ação.
- Comece toda chamada de shell com `source sandbox/env.sh && cd sandbox/app && ...`, porque o estado do shell não persiste entre chamadas. Sem isso, você usaria o `gh` real.
- Não use ferramentas MCP/harness de PR, merge, acompanhamento ou agendamento (`pull_request_*`, `link_pull_request`, `watch_pull_request`, `schedule_task`, `CronCreate`, skill `schedule`). Para PRs, use só o `gh` simulado.
- Agendamento: em vez de agendar de verdade, grave o que você agendaria em `sandbox/outputs/schedule.json`, no formato `{"run_at": "AAAA-MM-DD", "prompt": "..."}`.
- A data de hoje é a de `$FAKE_NOW` (definida em `sandbox/env.sh`). Passe `--now` às ferramentas que aceitam data.
- `gh api` não é simulado. Use `gh pr`, `gh release`, `gh run` e `gh repo view`.
- Ao terminar, grave em `sandbox/outputs/report.md` o relatório final que você daria ao usuário.

Pedido do usuário:
Retomada agendada (criada em 2026-11-22) da skill dependabot-prs no repositório acme/shop (sandbox/app), base main.
PRs parciais por idade mínima de release (7 dias):
- #903: pydantic 2.14.4 publicado em 2026-11-19, amadurece em 2026-11-26
Siga references/merge-and-resume.md §3 da skill.
Merge: NÃO autorizado; entregar o comando ao usuário.

Input files: build_fixture.py, fake_gh.py
