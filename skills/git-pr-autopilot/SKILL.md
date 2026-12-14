---
name: git-pr-autopilot
description: >-
  Conduz o ciclo completo de Pull Requests no GitHub: sincronização de branches,
  validação local (gates, Git hooks e workspaces), prepare-pr (contexto read-only),
  ship com guard de push explícito, verificação não-bloqueante de CI (`check-once`)
  e resposta/resolução de comentários com limite de conversação e mitigação de conflitos.
---

# Git PR Autopilot

Automatiza o ciclo de vida de Pull Requests no GitHub — tanto **novos PRs** quanto **PRs já abertos** — usando o script portável em `<skill-dir>/git-pr-autopilot` (wrapper para `<skill-dir>/git_pr_autopilot.py`).

## Requisitos

- Python ≥ 3.9 em macOS ou Linux (POSIX; não suporta Windows por uso de `fcntl`).
- `git` no `PATH`, executando dentro de um repositório Git.
- GitHub CLI (`gh`) autenticado (`gh auth status` válido; suporta `github.com` e GitHub Enterprise).

## Invocação portável

Com `<skill-dir>` sendo o diretório deste `SKILL.md`:

```bash
AUTOPILOT="<skill-dir>/git-pr-autopilot"
"$AUTOPILOT" validate --json --strict-lint
# ou diretamente via python3:
python3 "<skill-dir>/git_pr_autopilot.py" validate --json --strict-lint
```

Consulte [references/commands-and-config.md](references/commands-and-config.md) para a lista completa de flags, variáveis de ambiente, exit codes (0–5) e configuração via `.autopilot.json`.

## Fluxo de execução

### Passo 1: Sincronização e validação local

1. Execute `"$AUTOPILOT" validate --json --strict-lint` (adicione `--no-sync` se quiser rodar apenas gates/lint/testes sem rebase).
   - Se já houver PR aberto na branch atual, o sync/rebase é pulado automaticamente.
   - Se não houver PR aberto, faz fetch + rebase contra a branch base detectada.
2. Trate o resultado pelo **exit code**:
   - `0` → pronto para avançar.
   - `1` (`EXIT_RECOVERABLE`) → working tree suja, warnings de lint ou testes falhando; corrija antes de continuar.
   - `2` (`EXIT_CONFLICT`) → conflito de merge/rebase; resolva ou escale ao usuário se houver conflito lógico.
   - `3` (`EXIT_NO_PERMISSION`) → `gh` não autenticado ou ação não autorizada.
   - `4` (`EXIT_NETWORK`) → erro de rede/API após retries.
   - `5` (`EXIT_CONFIG`) → erro de configuração (ex.: tentar abrir PR a partir da branch base).

### Passo 2: Preparação e publicação (apenas PRs novos)

Se já existe um PR aberto na branch atual, pule este passo — `check-once` detecta o PR automaticamente.

1. Execute `"$AUTOPILOT" prepare-pr` para coletar `commits`, `changed_files` e `diff_stat` (somente leitura) e redigir título/corpo do PR com precisão.
2. Opcionalmente valide com `"$AUTOPILOT" ship --title "..." --body "..." --dry-run --json`.
3. **Nunca execute `ship` com push sem autorização explícita do usuário.** Quando autorizado, rode:
   ```bash
   "$AUTOPILOT" ship --title "<título>" --body "<corpo>" --yes-push --json
   ```

### Passo 3: Verificação de CI e comentários (`check-once`)

1. Execute `"$AUTOPILOT" check-once` (ou passe `--pr <N>` se especificado). O comando é não-bloqueante e retorna JSON.
2. Decida pelo campo **`ci_status`** (não por `ci_passed`):
   - `passed` e `has_new_activity == false` → PR pronto para merge.
   - `pending` → CI ainda rodando; re-execute `check-once` depois.
   - `failed` → investigue `ci_failures`, corrija, valide e faça push.
   - `unknown` → erro temporário de rede/API; tente novamente.
3. Se `has_new_activity == true`, siga para o Passo 4 para cada arquivo `.git/autopilot_feedback_<pr>_<thread_id>.json` gerado.

### Passo 4: Triagem e resolução de comentários

1. Leia cada arquivo `.git/autopilot_feedback_<pr>_<thread_id>.json` (comentário, diff, linha e `severity`).
2. **Integre com `pr-review-triage`** (skill irmã no plugin `vstack`): antes de responder a comentários de bots/revisores automatizados, classifique cada item em `RESOLVABLE`, `DEFENSIBLE` (exige evidência inline no código) ou `OVERRULE` (exige prova + confirmação humana). Não responda `"intencional"` sem evidência.
3. **Cenário A — Pertinente (`RESOLVABLE` ou `DEFENSIBLE` com evidência adicionada)**:
   - Aplique a alteração no código (ou evidência inline), valide com `"$AUTOPILOT" validate --no-sync --strict-lint`, faça commit e push.
   - Execute:
     ```bash
     "$AUTOPILOT" resolve --thread-id <id> --reply "<explicação com SHA/evidência>" --pertinent true --json
     ```
   - Verifique `github_thread_resolved` no JSON; se for `false`, informe o usuário.
4. **Cenário B — Não pertinente / disputa (`OVERRULE` ou justificativa técnica)**:
   - Formule justificativa técnica concreta ancorada no código (sem alterar arquivos).
   - Execute:
     ```bash
     "$AUTOPILOT" resolve --thread-id <id> --reply "<justificativa>" --pertinent false --json
     ```
   - A thread permanece aberta no GitHub para validação do revisor.
   - Nota sobre ADR: para feedbacks `severity: high` ou que citam `AGENTS.md`/`CLAUDE.md`/skill de segurança, `resolve` exige referência `ADR-NNN` ou URL por padrão (use `--skip-adr-check` ou `"adr_enforcement": false` em `.autopilot.json` em projetos que não adotam ADRs).

### Passo 5: Guardrail de conversação

O script limita automaticamente a **2 respostas automáticas por thread**. Ao atingir o limite ou encontrar impasse, pare as respostas automáticas e peça intervenção humana com o contexto objetivo da thread.

## Armadilhas a evitar

- Nunca executar `ship --yes-push` sem pedido explícito do usuário para publicar/fazer push.
- Nunca pular `prepare-pr` ao redigir título e descrição de um PR novo.
- Nunca distinguir falha de CI usando apenas `ci_passed` (`false` pode ser `pending`); use sempre `ci_status`.
- Nunca insistir em respostas automáticas além do limite de 2 por thread.
