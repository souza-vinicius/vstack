---
name: dependabot-prs
description: Triagem e resolução em lote de PRs abertos do Dependabot em qualquer repositório GitHub. Inventaria e classifica os PRs por risco (major/minor/patch, produção/desenvolvimento, CI, conflitos), revisa changelogs e breaking changes contra o uso real no código, conserta CI quebrado e conflitos de lockfile (comentando @dependabot rebase/recreate ou corrigindo numa branch nova) e unifica todas as atualizações num PR combinado (aplica tudo, builda, testa e executa o app, elimina as atualizações que quebram ou que violam a idade mínima de release do repositório até achar um conjunto sadio) que fecha os originais via "Closes #N" no merge. Faz o merge do PR combinado só quando o usuário pede explicitamente e o CI está verde, e agenda a retomada dos PRs que ficaram parciais por releases novas demais. Use sempre que o usuário mencionar PRs do Dependabot, bumps de dependências acumulados ou retomada de PR parcial, mesmo sem dizer "dependabot", com frases como "tenho 15 PRs do dependabot, o que dá pra mergear?", "o CI de todos quebrou depois do bump do eslint", "junta os PRs do dependabot num só e mergeia se passar", "aplica as atualizações e garante que o app funciona", "retoma o #817 que ficou parcial", "dependabot PRs triage".
---

# PRs do Dependabot em lote

## Limites (valem para toda a skill)

Permitido sem perguntar: ler PRs, checks e logs; comentar em PRs; comentar `@dependabot rebase` e `@dependabot recreate`; criar branch local nova, fazer push dela e abrir **um PR novo**; no corpo desse PR, `Closes #N` para cada PR original incluído **por completo** (gerado por `scripts/combined_body.py`); agendar a retomada dos PRs parciais por idade de release (passo 6).

Permitido só quando o pedido do usuário autoriza merge com palavras dele ("mergeia", "pode fazer merge", "merge se passar"): fazer squash-merge **do PR combinado** (ou, numa retomada, do PR do Dependabot que restou) depois de todos os checks obrigatórios verdes. Pedidos como "junta", "unifica" ou "garante que funciona" não autorizam merge; neles, pare no PR aberto e entregue o comando pronto.

Proibido: aprovar PRs; fazer merge sem a autorização acima, com checks vermelhos/pendentes, ou contornando proteção de branch (`--admin`, review obrigatória faltando); mergear PRs originais que foram combinados; ligar auto-merge; fechar ou reabrir PRs diretamente; `Closes #N` para PR incluído só em parte ou fora do conjunto (fechar um PR do Dependabot sem merge o faz tratar a versão como recusada); qualquer outro comando `@dependabot` (`merge`, `squash and merge`, `close`, `ignore ...`); push em branches `dependabot/*`; editar `.github/dependabot.yml` ou permissões/secrets de CI sem pedido explícito. Quando uma dessas for a ação certa, recomende ao usuário com o comando pronto.

Antes de qualquer ação, leia as regras do repositório (AGENTS.md, CONTRIBUTING, templates de PR, políticas de dependência como idade mínima de release). Elas têm precedência sobre esta skill. Se o harness tiver ferramentas próprias de PR (ex.: `pull_request_merge`, `pull_request_create`) ou de agendamento, use-as no lugar do `gh` equivalente.

## Fluxo

- Triagem ou revisão: passos 1 a 3.
- Unificar/juntar/aplicar tudo: passo 1 e direto ao passo 4 (passos 2 e 3 como apoio quando algo quebrar), depois 5 e 6.
- Retomada de PR parcial (agendada ou pedida): [references/merge-and-resume.md](references/merge-and-resume.md) §3.

### 1. Inventário

Na raiz do repositório (ou passe `--repo OWNER/NAME`), com `<skill-dir>` sendo o diretório deste SKILL.md:

```bash
python3 <skill-dir>/scripts/inventory.py              # tabela markdown
python3 <skill-dir>/scripts/inventory.py --format json  # detalhes completos por dependência
```

O script é somente leitura (só `gh pr list`/`gh pr view`) e já ordena por ação e risco. Ele lê os metadados `updated-dependencies` que o Dependabot grava no commit, então funciona também para PRs agrupados.

Colunas importantes:
- **Action**: `rebase` (conflito/atrás da base) → `fix-ci` → `wait-ci` → `review` (verde, sem conflito) → `draft`.
- **Risk** (maior risco entre as dependências do PR): `high` = major, bump de minor em `0.x` (mostrado como `major (0.x)`) ou versão desconhecida; `medium` = minor de dependência de produção; `low` = patch, ou minor de dependência de desenvolvimento.
- **Same dependency in more than one PR**: PRs sobrepostos; vão juntos ou um deles fica obsoleto.
- `⚠ non-Dependabot commits` (`foreign_commits` no JSON): alguém fez push na branch; `@dependabot rebase` vai recusar e `recreate` descarta esses commits.

O risco é uma heurística. Ajuste-o depois da revisão de changelog (ex.: patch de framework com mudança de comportamento sobe; major de ferramenta só usada em dev pode descer).

### 2. Revisar changelogs

Para cada dependência `medium`/`high`, siga [references/changelog-review.md](references/changelog-review.md): ler as releases entre as versões, confrontar com o uso no código e dar veredito **seguro**, **precisa de ajuste** ou **bloquear**. PRs `low` com CI verde dispensam leitura de changelog, salvo pacotes centrais (framework web, ORM, SDK de pagamento, auth) ou aviso de segurança.

### 3. Consertar conflitos e CI

Siga [references/fixing-prs.md](references/fixing-prs.md):
- `rebase`: comente `@dependabot rebase` (ou `recreate`, depois de avisar sobre commits que serão perdidos). PRs no mesmo `ecosystem:dir` conflitam entre si a cada merge: não peça rebase em todos ao mesmo tempo, prefira o PR combinado.
- `fix-ci`: leia o log da falha antes de agir; distinga CI da base quebrado, secrets indisponíveis para o Dependabot, gate de idade de release, breaking change real e flakiness. Ajuste de código vai em branch nova, nunca na branch do Dependabot.
- `wait-ci`: não aja; reporte e reavalie depois.

### 4. Unificar num PR combinado

Siga [references/combined-pr.md](references/combined-pr.md):
1. Validar a base primeiro (baseline); só falha nova conta contra as atualizações.
2. Aplicar **todas** as atualizações numa branch nova; risco alto não exclui ninguém de antemão.
3. Alinhar o que fixa versões fora do lockfile: `overrides`/`resolutions` da raiz, testes de contrato e configs que citam a versão antiga.
4. Validar de verdade: install limpo; build, lint, typecheck e testes; gates de política (idade mínima de release); app sobe e passa num teste rápido; skill de QA do repositório, se houver; build mobile quando houver apps nativos afetados.
5. Se falhar, eliminar **por atualização** (não pelo PR inteiro), guiado pelo erro ou por bisseção, até achar um conjunto sadio; registrar cada eliminação com o motivo e, se for idade de release, a data em que a versão amadurece.
6. Gerar o corpo com `scripts/combined_body.py` (`Closes #N` só para PRs incluídos por completo), fazer push, abrir o PR e comentar nos originais.

### 5. Merge (só com autorização explícita)

Com autorização (ver Limites), siga [references/merge-and-resume.md](references/merge-and-resume.md) §1: esperar o CI do PR combinado, mergear só com todos os checks obrigatórios verdes e conferir que os originais completos fecharam e os parciais continuam abertos. Sem autorização, pare no PR aberto.

### 6. Agendar a retomada dos parciais

Se alguma atualização ficou de fora **só** por idade mínima de release, agende uma retomada para a data em que a última delas amadurece, conforme [references/merge-and-resume.md](references/merge-and-resume.md) §2. Atualizações eliminadas por quebra não ganham retomada: o Dependabot as reabre na próxima versão.

## Relatório final

Responda nesta ordem:

1. Resumo: quantos PRs, quantos prontos para o usuário mergear (ou mergeados), quantos com ação pendente.
2. Tabela por PR: `#N | atualização | risco | CI | veredito | próxima ação (de quem)`.
3. O que a skill fez: comentários postados (PR e texto), branch/PR combinado criado com link, quais PRs ele fecha no merge (`Closes`) e quais ficam abertos; merge feito (commit) ou não feito e por quê.
4. Atualizações eliminadas, cada uma com o motivo (e data de maturidade, se for idade de release), e ajustes de código feitos.
5. Retomada agendada: data, PRs e o que ela fará; ou por que não foi agendada.
6. O que fica com o usuário, com comandos prontos (ex.: `gh pr merge 123 --squash`, `@dependabot ignore this major version` no #456, cadastrar secret X em *Dependabot secrets*).
7. Validação por nível (baseline, build/testes, gates de política, app rodando, QA, mobile): resultado, ou não executado e por quê.
