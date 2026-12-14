# Arquitetura e receitas do Makefile de CI

Padrões que valem para qualquer provedor de CI. Os nomes de alvo e de variável são exemplos:
antes de copiar um padrão, veja se o Makefile do repositório já tem um equivalente e use o
nome que ele usa.

## Sumário

1. [Camadas e nomes](#1-camadas-e-nomes)
2. [Shell das receitas](#2-shell-das-receitas)
3. [Variáveis que o CI sobrescreve](#3-variáveis-que-o-ci-sobrescreve)
4. [Base de comparação](#4-base-de-comparação)
5. [Scanners que saem com 1 quando há findings](#5-scanners-que-saem-com-1-quando-há-findings)
6. [Ferramenta fixada pela própria receita](#6-ferramenta-fixada-pela-própria-receita)
7. [Servidor efêmero dentro da receita](#7-servidor-efêmero-dentro-da-receita)
8. [Serviços: container do CI e compose local descartável](#8-serviços-container-do-ci-e-compose-local-descartável)
9. [Agregadores só em modo serial](#9-agregadores-só-em-modo-serial)
10. [Checks que dependem de PR e o perfil PR](#10-checks-que-dependem-de-pr-e-o-perfil-pr)
11. [Relatórios, ajuda e comentários](#11-relatórios-ajuda-e-comentários)

## 1. Camadas e nomes

```make
# Configuração: defaults sobrescrevíveis, nada executado no parse
TOOL_VERSION ?= 1.2.3
TEST_DB_PORT ?= 5455

# Checks atômicos: um por step de validação do CI
backend-lint: ## Ruff check + format (backend)
	cd backend && uv run ruff check . && uv run ruff format --check .

# Jobs: encadeiam os atômicos na ordem do job do CI
ci-backend: backend-deps backend-lint backend-test ## Job `backend` do CI
	@$(assert_serial)

# Perfis: por ambiente disponível
ci-local: ci-backend ci-frontend ci-gates ## Sem serviços nem PR
	@$(assert_serial)
ci-local-full: ci-local ci-integration e2e ## + Docker, browser, SDK
	@$(assert_serial)
```

- Os nomes seguem prefixos estáveis (`<área>-<check>` para atômicos, `ci-<job>` para jobs), para
  que o mapeamento job → alvo seja óbvio no teste de paridade.
- Os pré-requisitos ficam na mesma linha da regra. Um parser simples de teste lê as regras linha a
  linha e perde pré-requisitos em linha de continuação.
- Um alvo que só faz sentido no CI (ele roda entre um `restore` e um `save` de cache, por exemplo)
  não entra no alvo de job. Deixe um comentário dizendo por quê.
- Todo alvo vai para o `.PHONY`.

## 2. Shell das receitas

Fixe o shell e as flags no topo: `SHELL := /usr/bin/env bash` e
`.SHELLFLAGS := -euo pipefail -c`.

- Cada linha da receita roda num shell próprio. Um `cd` não vale para a linha seguinte, então
  escreva `cd dir && cmd` em cada linha que precisa do diretório. É isso que substitui o diretório
  de trabalho do step do CI.
- `$$var` é variável do shell. `$(VAR)` é variável do make.
- Lógica com estado entre comandos (PID, status) fica numa linha lógica só, com `; \` no fim de
  cada linha física.
- Para capturar o status de um comando sem abortar a receita (por causa do `-e`), comece com
  `set +e;`.
- Para chamar outro alvo de dentro de uma receita, use `$(MAKE) alvo`, nunca `make alvo`, porque
  só o `$(MAKE)` propaga as flags e as variáveis da linha de comando.

## 3. Variáveis que o CI sobrescreve

Precedência no GNU make: a linha de comando (`make X=1`) vence o ambiente, e o ambiente vence o
`?=`. O ambiente **não** vence uma variável definida com `:=` ou `=`, a menos que se use `make -e`.

| Caso | Padrão |
|---|---|
| Valor que o `environment` do step do CI deve trocar | `VAR ?= default` no topo |
| Valor que só o shell da receita lê | `$${VAR:-default}` dentro da receita |
| Valor que o CI precisa forçar mesmo contra `.env` ou ambiente (porta de container de serviço) | override na linha: `make alvo PORT=5432` |
| Variável que o binário lê do ambiente e que não muda o check (CA de TLS, por exemplo) | fica no `environment` do step |

## 4. Base de comparação

Um check que compara com uma base (compatibilidade de API, idade de dependência, tamanho de
dependência) busca a base sozinho, e o step de fetch do CI deixa de existir.

```make
api-compat: ## Compatibilidade da API contra a base (GATE_BASE=origin/main)
	git fetch origin main:refs/remotes/origin/main 2>/dev/null || true
	python3 scripts/check-api-compat.py --base-ref "$${GATE_BASE:-origin/main}"
```

- A base é uma variável com default na branch principal. O perfil PR exporta o SHA da base do
  PR, o que faz PRs empilhados compararem com a base certa.
- Use `--depth` só num clone que já é raso (confira com `git rev-parse --is-shallow-repository`).
  Num clone completo, ele tornaria raso o `.git` que as worktrees compartilham.
- O fetch tolera falha (`|| true`): sem rede, o check compara com a referência local.

## 5. Scanners que saem com 1 quando há findings

Muitos scanners (Semgrep, Bandit e outros) saem com 1 quando encontram algo, e o gate fica num
relatório depois. Qualquer outro código é falha do próprio scanner:

```make
scan-json: ## Scanner → scan.json (o gate fica em scan-report)
	set +e; scanner --json --output scan.json; \
	status=$$?; \
	if [ $$status -ne 0 ] && [ $$status -ne 1 ]; then exit $$status; fi; \
	[ -s scan.json ] || echo '{"results": []}' > scan.json
```

Sem o `set +e`, o `-e` das `.SHELLFLAGS` mata a receita no exit 1, e o tratamento do status nunca
roda. No CI, os steps de JSON e de relatório rodam mesmo depois de falha (`when: always`,
`if: always()` ou equivalente).

## 6. Ferramenta fixada pela própria receita

Quando a ferramenta tem um executor que provisiona uma versão exata (`uvx`, `npx --yes pkg@x`,
`go run pkg@vX`), a receita usa a versão fixada em vez de depender de um passo de instalação e de
cache no CI:

```make
SCANNER_VERSION ?= 1.170.0
scan-json:
	set +e; uvx --from scanner==$(SCANNER_VERSION) scanner ...
```

O CI perde o passo de instalação e o cache (que pode estragar quando a imagem muda), e a máquina
local passa a usar a mesma versão do CI. Um bump de versão segue a política de dependências do
repositório. Binários sem gerenciador continuam instalados no config, com checksum, como
bootstrap.

## 7. Servidor efêmero dentro da receita

Os steps "subir em background + esperar a porta + rodar o scan" viram um alvo só:

```make
dast: ## Sobe a API efêmera, espera a porta e roda o scan com gate
	@$(call assert_port_free,127.0.0.1/8000)
	set -m; cd backend && uv run uvicorn app:app --port 8000 & \
	PID=$$!; set +m; \
	trap 'kill -- -$$PID 2>/dev/null || kill $$PID 2>/dev/null || true' EXIT; \
	$(call wait_tcp,127.0.0.1/8000,30); \
	STATUS=0; scanner --target http://127.0.0.1:8000 --gate || STATUS=$$?; \
	if command -v extra-scanner >/dev/null; then extra-scanner ... || true; fi; \
	exit $$STATUS
```

- `assert_port_free` falha logo se a porta já responde, porque senão o scan testaria um servidor
  antigo.
- `set -m` põe o servidor num grupo de processos próprio, e o `kill -- -PID` derruba o grupo
  inteiro. Executores como `uv run` e `npx` criam processos filhos que um `kill PID` deixaria
  vivos.
- `wait_tcp` testa a porta com um probe que tem timeout, como
  `python3 -c 'socket.create_connection((h, p), timeout=1)'`. O macOS não tem `timeout`, e
  `/dev/tcp` do bash não tem timeout de conexão (um listener travado bloqueia para sempre).
- Um scan opcional roda com `command -v` e `|| true`, e o status do gate é preservado à parte.
- Sempre `127.0.0.1`. Em host IPv6, `localhost` resolve para `::1` primeiro, onde outro processo
  pode estar ouvindo.

## 8. Serviços: container do CI e compose local descartável

No CI, o banco e o cache vêm como containers de serviço do provedor, nas portas padrão. Na máquina
local, o Makefile sobe serviços descartáveis próprios. Por isso há dois alvos:

- `integration-tests`: só migrações e testes, que é o que o step do CI chama, com as portas do
  container passadas como override;
- `test-integration`: sobe os serviços, espera as portas e chama `$(MAKE) integration-tests`. É o
  caminho local, e é ele que entra no perfil completo.

Regras do serviço local:

- **Portas dedicadas com default simples** (`TEST_DB_PORT ?= 5455`). Nunca derive essas portas das
  variáveis do ambiente de dev: esse acoplamento fez os testes de integração usarem o banco de dev
  e apagarem esse banco.
- **`127.0.0.1` nas URLs, nas esperas e no bind** das portas publicadas.
- **A receita exporta para o compose as portas que o make resolveu,** para que a interpolação do
  compose não divirja das esperas quando um `.env` sobrescreve as variáveis.
- **O compose é standalone,** sem empilhar no compose de produção, sem volumes nomeados e sem
  interpolação obrigatória (`${VAR:?}`). Ele deve subir num clone limpo, sem `.env`.
- **O nome do projeto compose leva um hash do caminho do checkout,** para que worktrees
  concorrentes não compartilhem nem derrubem os serviços umas das outras. Calcule o hash no shell
  da receita, não com `$(shell)` no parse, e leia o diretório atual dentro do próprio interpretador
  em vez de interpolar o caminho entre aspas (um apóstrofo no caminho quebraria as aspas). Um
  sufixo vazio deve falhar fechado: sem ele, todos os checkouts cairiam num projeto só, e o `down`
  derrubaria serviços de outro checkout.
- **`down -v` antes de `up -d`.** O banco sempre parte do zero, como no CI.

## 9. Agregadores só em modo serial

Alvos de job e de perfil encadeiam passos que dividem estado (relatório de cobertura, cache de
build). Com `make -j`, esses passos correm em paralelo e dão falso verde. Todo agregador começa
com uma guarda que aborta em modo paralelo:

```make
mj_bundle = $(if $(filter -% %=%,$(firstword $(MAKEFLAGS))),,$(findstring j,$(firstword $(MAKEFLAGS))))
assert_serial = $(if $(filter --jobserver-%,$(MAKEFLAGS))$(mj_bundle),$(error agregadores não aceitam -j))
```

- `-jN` aparece como token `--jobserver-*` no `MAKEFLAGS`. O `-j` sem número não cria jobserver e
  só aparece na primeira palavra do `MAKEFLAGS`, junto com as outras flags de uma letra.
- Procurar a substring `-j` no `MAKEFLAGS` dá falso positivo, porque ele também carrega as
  atribuições da linha de comando (`GATE_BASE=feature/ci-job`).
- A guarda é a **primeira** linha da receita, e o `$(error)` dispara até com `make -n`.
- Para coletar todas as falhas numa rodada, use `make -k`.

## 10. Checks que dependem de PR e o perfil PR

Um check que precisa de PR, base, head ou credencial falha alto quando a entrada falta. Nunca pule
em silêncio:

```make
pr-lint: ## Valida body e commits do PR aberto (PR=<n>)
	@PR_NUMBER=$${PR:?passe PR=<número do PR>} bash scripts/pr-lint.sh
```

Esses alvos ficam fora dos perfis rápido e completo. Quem os chama é o perfil PR, um script que:

- exige que o PR esteja aberto e que `HEAD` seja o head do PR;
- exige árvore limpa, incluindo arquivos não rastreados (o runner de testes coleta esses
  arquivos), e passa `--untracked-files=normal` explicitamente para não depender da config do
  usuário;
- fixa a base pelo SHA que a plataforma reporta e falha se o fetch trouxer outro (um remote de
  fork desatualizado faria o diff contra a base errada);
- roda o perfil completo com `-k` e depois os adaptadores de PR, mesmo que o perfil falhe;
- relê o PR no fim e falha se o estado, o head ou a base mudaram durante a rodada.

## 11. Relatórios, ajuda e comentários

- **Relatórios no `.gitignore`.** Todo gate que grava relatório no repositório precisa da entrada
  correspondente no `.gitignore`, senão o perfil PR vê o arquivo como não rastreado. A publicação
  de artefatos do CI continua apontando para os mesmos caminhos.
- **Ajuda no idioma da documentação.** O texto depois de `## ` é o que o `make help` mostra.
- **Comentários no idioma do código,** explicando o porquê das escolhas que não são óbvias:
  portas, hash do projeto, guarda serial, cache intercalado.
- **Comentário no config do CI** quando um step `make` passa a fazer o que antes eram vários
  steps, para quem estranhar o sumiço deles.
