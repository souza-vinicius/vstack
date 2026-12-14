# Referência de Subcomandos e Configuração — `git-pr-autopilot`

Todos os subcomandos aceitam `--json` para emitir saída estruturada no `stdout` (logs humanos vão para `stderr`).

## Exit codes

Decisões programáticas devem usar o exit code, não strings de log:

| Código | Constante | Significado |
| --- | --- | --- |
| `0` | `EXIT_OK` | Sucesso |
| `1` | `EXIT_RECOVERABLE` | Working tree suja, lint warnings (`--strict-lint`) ou testes falhando |
| `2` | `EXIT_CONFLICT` | Conflito de merge ou falha de sync/rebase |
| `3` | `EXIT_NO_PERMISSION` | `gh` não autenticado ou push/PR não autorizado |
| `4` | `EXIT_NETWORK` | Falha de rede ou API GitHub após retries |
| `5` | `EXIT_CONFIG` | Configuração inválida (ex.: PR a partir da branch base, regra de ADR sem token) |

## Variáveis de ambiente

| Variável | Efeito |
| --- | --- |
| `AGENT_TOOL` | Nome da ferramenta no prefixo de reply (default: `Coding Agent`) |
| `AGENT_MODEL` | Modelo exibido no prefixo de reply (opcional) |
| `GIT_PR_AUTOPILOT_SCRIPT` | Caminho explícito para `git_pr_autopilot.py` |
| `GIT_PR_AUTOPILOT_ALLOW_PUSH` | `1` permite `ship` sem `--yes-push` (use apenas com autorização explícita do usuário) |
| `GIT_PR_AUTOPILOT_MAX_RETRIES` | Máximo de retries em rate-limit/rede (default: `3`) |

## Subcomandos

### `validate`

```bash
<skill-dir>/git-pr-autopilot validate [--target <branch>] [--force] [--no-sync] [--json] [--strict-lint]
```

- Auto-detecta PR aberto na branch atual; se existir, pula rebase/sync destrutivo.
- Se não houver PR aberto, faz `git fetch` + rebase contra a target branch (exceto com `--no-sync`).
- Executa `pre_push_gates` (se configurado ou se existir `scripts/pre-push-gates.sh`), depois verifica hooks reais (`core.hooksPath` ou `.git/hooks`, ignorando stubs noop) ou descobre workspaces automaticamente (Python, Node, Go, Rust, Ruby, Maven, Gradle).
- Use `--strict-lint` para falhar com exit code `1` em warnings de lint.
- Campo `mode` no JSON: `pre_push_gates` | `pre_push_gates_failed` | `hooks_skip` | `manual` | `no_workspaces` | `none`.

### `prepare-pr`

```bash
<skill-dir>/git-pr-autopilot prepare-pr
```

Coleta contexto read-only em JSON (`branch`, `base_branch`, `base_ref`, `dirty`, `uncommitted_files`, `commits`, `changed_files`, `diff_stat`, `existing_pr`) sem fazer push.

### `ship`

```bash
<skill-dir>/git-pr-autopilot ship --title "<title>" --body "<body>" --yes-push [--target <branch>] [--dry-run] [--draft] [--json]
```

- Requer `--yes-push` ou `GIT_PR_AUTOPILOT_ALLOW_PUSH=1`.
- Use `--dry-run` para validar o plano em JSON sem push nem criação de PR.

### `check-once`

```bash
<skill-dir>/git-pr-autopilot check-once [--pr <pr_number>]
```

Verificação não-bloqueante de CI e threads de review via GraphQL (com fallback REST). Retorna JSON com:
- `ci_status`: `passed` | `failed` | `pending` | `unknown` (use este campo em vez de `ci_passed`).
- `ci_blocked`: `true` apenas em falha real (`ci_status == "failed"`).
- `ci_failures`, `pending_feedbacks` e `has_new_activity`.

### `resolve`

```bash
<skill-dir>/git-pr-autopilot resolve --thread-id <id> --reply "<explicacao>" --pertinent <true|false> [--pr <pr_number>] [--skip-adr-check] [--json]
```

- Posta resposta com marker `<!-- git-pr-autopilot -->` e respeita o limite de 2 respostas automáticas por thread.
- `--pertinent true`: resolve a thread no GitHub via GraphQL (`resolveReviewThread`).
- `--pertinent false`: responde sem fechar a thread, deixando para validação do revisor.
- **ADR enforcement**: ativo por padrão para comentários `severity: high` ou que citam `AGENTS.md`/`CLAUDE.md`/skill de segurança, exigindo referência `ADR-NNN` ou URL no reply (exit code `5`). Desabilite por chamada com `--skip-adr-check` ou no repositório via `"adr_enforcement": false` em `.autopilot.json`.

## Configuração (`.autopilot.json`)

Arquivo opcional na raiz do repositório. Veja também [`autopilot.example.json`](../autopilot.example.json):

```json
{
  "default_base": "main",
  "pre_push_gates": "scripts/pre-push-gates.sh",
  "adr_enforcement": true,
  "workspaces": [
    {
      "path": "apps/api",
      "type": "python",
      "lint": "ruff check . && mypy src",
      "test": "pytest"
    },
    {
      "path": "apps/web",
      "type": "node",
      "lint": "npm run lint && npm run type-check",
      "test": "npm run test"
    }
  ]
}
```
