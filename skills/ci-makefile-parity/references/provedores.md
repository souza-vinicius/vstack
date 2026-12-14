# Provedores de CI: onde fica cada coisa

O que muda entre provedores é só onde cada conceito fica no config. A arquitetura do Makefile é a
mesma em todos. Para um provedor fora da tabela, ache o equivalente de cada linha na documentação
dele antes de converter.

## Sumário

1. [Mapa de conceitos](#mapa-de-conceitos)
2. [Ler o resultado do CI](#ler-o-resultado-do-ci)
3. [Sinais de falha do provedor](#sinais-de-falha-do-provedor)
4. [Diferenças que afetam a receita](#diferenças-que-afetam-a-receita)

## Mapa de conceitos

| Conceito | CircleCI | GitHub Actions | GitLab CI |
|---|---|---|---|
| Config | `.circleci/config.yml` | `.github/workflows/*.yml` | `.gitlab-ci.yml` |
| Step de validação (vira `make <alvo>`) | `run:` (string ou mapa com `command`) | `run:` de um step | uma linha de `script:` |
| Diretório de trabalho (remover no step `make`) | `working_directory` do step | `working-directory` do step, `defaults.run.working-directory` | um `cd` no script |
| Filtro de caminho (precisa casar o Makefile) | sem filtro nativo por job: orb `path-filtering` ou um comando que chama `circleci step halt` | `on.<evento>.paths` e `paths-ignore`, ou uma action de filtro dentro do job | `rules: - changes:` |
| Instalação do toolchain (fica no config) | `run` de instalação, orbs, comandos reutilizáveis | `actions/setup-*`, `run` de instalação | `image:`, `before_script:` |
| Cache (fica no config) | `restore_cache`, `save_cache` | `actions/cache`, `cache:` das setup actions | `cache:` |
| Serviços (fica no config) | imagens secundárias em `docker:` | `services:` do job | `services:` |
| Relatórios e artefatos (ficam no config) | `store_test_results`, `store_artifacts` | `actions/upload-artifact`, actions de relatório | `artifacts:` (`reports: junit:`) |
| Rodar mesmo depois de falha | `when: always` | `if: always()` | `when: always` |
| Processo em background (vai para a receita) | `background: true` | `cmd &` no step | `cmd &` no script |
| Validar o config | `circleci config validate` | `actionlint` (ferramenta externa) | `glab ci lint` |

## Ler o resultado do CI

- Prefira as ferramentas de PR e de CI do host (leitura de checks, logs da falha, re-execução).
  Sem elas, use o CLI: `gh pr checks <n>` e `gh run view <id> --log-failed` (GitHub),
  `glab ci status` e `glab ci view` (GitLab), e o `circleci` CLI ou a API (CircleCI). Os jobs de
  CircleCI e GitLab também aparecem como checks no PR quando a integração está ativa.
- Para esperar um resultado, use o mecanismo de espera ou de notificação do host. Não faça loop
  de polling com `sleep` nem `--watch`.
- Ao ler um log de falha, ache primeiro o step que falhou e o alvo que ele chama. Reproduzir esse
  alvo localmente é mais rápido e mais confiável que reler o log várias vezes.

## Sinais de falha do provedor

Nenhum destes sinais vem de um check. Diante deles, siga o fluxo B do SKILL.md (validação local
com os perfis do Makefile).

| Sinal | Como aparece |
|---|---|
| Sem créditos ou cota | todos os jobs falham em segundos ou ficam como não executados; o primeiro job (gate) falha sem log de comando; a UI ou o log falam em créditos, plano, cota de minutos ou limite de gasto |
| Billing bloqueado (GitHub Actions) | o job não inicia, com uma mensagem sobre pagamentos recentes que falharam ou limite de gasto |
| Sem runner | o job fica pendente indefinidamente ou é marcado como preso por falta de runner ativo |
| Provedor desativado no repositório | os checks do provedor não aparecem no PR, ou o config tem os triggers comentados ou só manuais |
| Fora do ar | falha de checkout, rede ou fila em vários repositórios ao mesmo tempo; confira a página de status do provedor |

As mensagens mudam com o tempo. Confirme pelo log ou pela UI, não pelo texto exato desta tabela.
Antes de concluir que é o provedor, veja se pelo menos um job rodou comandos do check: se rodou e
falhou, é falha de check (fluxo A).

## Diferenças que afetam a receita

- **Host dos serviços.** No CircleCI e no GitHub Actions (job fora de container), os serviços
  respondem em `localhost` ou `127.0.0.1` numa porta. No GitLab com executor Docker, eles
  respondem pelo hostname do serviço (`postgres`, `redis`). Exponha o host e a porta como
  variáveis `?=` e passe os dois como override no step.
- **`make` na imagem.** As imagens `cimg/*` do CircleCI e os runners Ubuntu do GitHub incluem
  `make`. Imagens slim e Alpine costumam não incluir, e então a instalação entra no bootstrap.
- **Shell do step.** Cada provedor tem o próprio shell e as próprias flags padrão. A receita não
  deve depender disso, porque o `Makefile` fixa `SHELL` e `.SHELLFLAGS`.
- **Clone raso e parcial.** Clones rasos ou blobless quebram fetches de base e scanners de
  histórico. A receita busca a base e checa se o clone é raso. Completar um clone parcial
  (refetch) é bootstrap e fica no config.
- **Variáveis do provedor** (`CIRCLE_*`, `GITHUB_*`, `CI_*`). Só os adaptadores leem essas
  variáveis, e sempre com fallback para a entrada explícita (`PR=<n>`), para que o mesmo alvo
  rode fora do CI.
