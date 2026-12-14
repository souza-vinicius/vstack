# Consertar conflitos e CI quebrado

## Conteúdo
1. Comandos do Dependabot permitidos
2. Conflito / branch desatualizada
3. CI falhando
4. Regenerar lockfile por ecossistema

## 1. Comandos do Dependabot permitidos

Só estes dois, como comentário no PR (`gh pr comment <N> --body "@dependabot rebase"`):

| Comando | Quando usar | Efeito colateral |
| --- | --- | --- |
| `@dependabot rebase` | Conflito, branch atrás da base, CI precisa rodar de novo sobre a base atual | Nenhum além de reexecutar o CI |
| `@dependabot recreate` | O `rebase` foi recusado porque o PR tem commits de outra pessoa, ou o lockfile do PR está corrompido | **Descarta** commits manuais na branch. Confira com o inventário (`foreign_commits`) e avise o usuário antes |

Proibidos nesta skill: `merge`, `squash and merge`, `close`, `reopen`, `ignore ...`, `unignore ...`, `cancel merge`. Se forem a ação certa, recomende ao usuário. (Quando o usuário autoriza merge, ele é feito com `gh pr merge` ou a ferramenta de PR do harness, nunca com `@dependabot merge`; ver `merge-and-resume.md` §1.)

Regras práticas:
- Um comentário por PR, uma vez. O Dependabot responde com reação/comentário; espere antes de repetir.
- PRs que mexem no mesmo lockfile (mesmo `ecosystem:dir` no inventário) entram em conflito entre si a cada merge. Não peça `rebase` em todos de uma vez: o usuário mergeia um, depois peça `rebase` no próximo. Ou junte-os num PR combinado (`combined-pr.md`).
- Por padrão o Dependabot já faz rebase automático de PRs com conflito; se não fez, o repositório pode ter `rebase-strategy: disabled` em `.github/dependabot.yml` ou o PR tem commits de terceiros.
- Nunca faça push em branch `dependabot/*`: o Dependabot deixa de gerenciar o PR. Ajustes de código vão numa branch nova (PR combinado ou PR de correção que referencia o original).

## 2. Conflito / branch desatualizada

`action = rebase` no inventário (`mergeable = CONFLICTING` ou `mergeStateStatus` `DIRTY`/`BEHIND`):

1. Sem `foreign_commits`: comente `@dependabot rebase`.
2. Com `foreign_commits`: mostre ao usuário quais commits seriam perdidos (`gh pr view <N> --json commits`) e só então `@dependabot recreate`.
3. Se o conflito vem de outro PR do Dependabot no mesmo `ecosystem:dir`, prefira o PR combinado.

## 3. CI falhando

`action = fix-ci`. Leia o log antes de qualquer hipótese:

```bash
gh pr checks <N>
gh run view <run-id> --log-failed        # GitHub Actions
```

Para CI externo (CircleCI, Buildkite etc.), siga o link do check (`gh pr checks <N>` mostra a URL).

Causas comuns, em ordem de frequência:

| Sintoma | Causa provável | Conserto |
| --- | --- | --- |
| Falha antiga que também ocorre na base | CI da base quebrado | Não é o PR. Reporte; `@dependabot rebase` depois que a base for corrigida |
| Gate de idade mínima de release (`release age`, `minimumReleaseAge`, "too young") | Versão publicada há menos dias que a política exige | Não é bug. Some sozinho na data de maturidade: no PR combinado, elimine a atualização e agende a retomada (`merge-and-resume.md` §2); PR isolado, `@dependabot rebase` depois da data |
| Check de sincronia de overrides/pins, ou teste que cita a versão antiga | O Dependabot não atualiza `overrides`/`resolutions` nem testes de pin | Alinhe numa branch nova (`combined-pr.md` §3a) |
| Erro de autenticação, secret vazio, `403` do `GITHUB_TOKEN` | Workflows disparados pelo Dependabot recebem token só de leitura e não veem os secrets do Actions (só os de Dependabot) | Reporte ao usuário: precisa cadastrar o secret em *Dependabot secrets* ou ajustar o workflow. Não altere permissões de workflow sem pedir |
| Erro de tipo, lint ou teste ligado à API do pacote | Breaking change | Revise o changelog (`changelog-review.md`) e faça o ajuste de código numa branch nova |
| Conflito de peer dependency / resolução | Pacotes do mesmo ecossistema precisam subir juntos (ex.: `@typescript-eslint/*`, `@sentry/*`, plugins) | Junte os PRs relacionados no PR combinado e regenere o lockfile uma vez |
| Lockfile inconsistente, checksum/verificação de dependências falha | Lockfile ou arquivo de verificação desatualizado | Regenerar (seção 4), em branch nova |
| Timeout, rede, runner | Flaky | Reexecute o job (`gh run rerun <run-id> --failed`) uma vez; se repetir, trate como falha real |

Antes de propor o conserto, reproduza localmente quando possível: `git fetch origin <branch> && git switch --detach origin/<branch>` e rode o comando que falhou no CI.

## 4. Regenerar lockfile por ecossistema

Objetivo: o lockfile reflete os manifests **sem** atualizar pacotes não pedidos. Nunca rode comandos de "upgrade geral" (`npm update`, `uv lock --upgrade`, `cargo update` sem `-p`, `bundle update` sem gem). Depois de regenerar, confira com `git diff --stat` que só os pacotes esperados mudaram.

| Ecossistema (branch) | Lockfile | Comando |
| --- | --- | --- |
| `npm_and_yarn` (npm) | `package-lock.json` | `npm install --package-lock-only` na raiz do workspace |
| `npm_and_yarn` (pnpm) | `pnpm-lock.yaml` | `pnpm install --lockfile-only` |
| `npm_and_yarn` (yarn berry / classic) | `yarn.lock` | `yarn install --mode=update-lockfile` / `yarn install` |
| `uv` | `uv.lock` | `uv lock` |
| `pip` (poetry) | `poetry.lock` | `poetry lock` (Poetry 2) ou `poetry lock --no-update` (Poetry 1) |
| `pip` (pip-tools) | `requirements*.txt` | `pip-compile` com as mesmas flags do cabeçalho do arquivo |
| `cargo` | `Cargo.lock` | `cargo update -p <crate> --precise <versão>` |
| `go_modules` | `go.sum` | `go mod tidy` |
| `bundler` | `Gemfile.lock` | `bundle lock --update <gem>` |
| `composer` | `composer.lock` | `composer update <vendor/pkg>` |
| `gradle` | lockfiles / `verification-metadata.xml` | `./gradlew dependencies --write-locks`; com verificação ligada, `./gradlew --write-verification-metadata sha256 help` |
| `swift` | `Package.resolved` | `swift package resolve` |
| `github_actions`, `docker` | sem lockfile | Em conflito, fique com a versão mais alta |

Siga o que o repositório documentar (AGENTS.md, CONTRIBUTING, Makefile) quando divergir desta tabela.
