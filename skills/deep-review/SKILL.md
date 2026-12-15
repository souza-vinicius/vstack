---
name: deep-review
description: >-
  Revisão profunda de código (Staff/Principal Engineer) para Pull Requests no GitHub
  e alterações locais não commitadas. Analisa diff, histórico Git, consumidores
  reversos, arquitetura, performance, bugs, regressões e linha de base de segurança,
  com modo somente leitura por padrão e flags opt-in para gerar/validar testes
  (--write-tests) ou postar revisão inline no GitHub (--post). Use quando o usuário
  pedir: revisar PR, code review profundo, deep review, analisar diff, encontrar
  bugs/regressões no PR, review local/staged/uncommitted changes. Não use para
  triagem de comentários de bots (use pr-review-triage) nem para publicar/vigiar
  ciclo de PR (use git-pr-autopilot).
---

# Deep Review


## Contrato de segurança

- **Somente leitura por padrão**: não crie, edite ou commite arquivos nem poste comentários no GitHub sem pedido explícito.
- **`--write-tests` (opt-in)**: cria testes unitários no workspace para expor bugs/regressões encontrados e **executa** cada teste para confirmar que falha no código atual.
- **`--post` (opt-in)**: publica a revisão com comentários inline no PR do GitHub (ignorado em revisões locais).
- Nunca empurre commits diretamente para a branch remota durante o review.

## Entrada

Aceita URL/número de PR, diff colado, nome de branch, ou `local` / `uncommitted` / `staged` (padrão local: `git diff HEAD`; para `staged`, `git diff --cached`).

Se nenhuma entrada for informada:
1. Verifique `git status --porcelain`; se houver alterações locais, pergunte se deve revisar as mudanças locais ou um PR específico.
2. Sem alterações locais, cheque se há PR aberto na branch atual (`gh pr view --json number,url,title`); se não houver, peça a entrada.

## Fluxo

Execute os estágios em ordem. Cada estágio comprime o contexto para o próximo — nunca despeje arquivos inteiros na resposta final. Se o host suportar subagentes read-only, os Estágios 1 e 2 podem ser delegados mantendo exatamente os mesmos contratos de saída; caso contrário, execute-os sequencialmente.

### Estágio 1 — Contexto histórico e superfície de impacto


1. Leia o diff e liste os arquivos da entrada exata: PR no SHA informado, branch contra a base confirmada (`git diff base...branch`), diff colado ou modo local escolhido. Informe lacunas, inclusive arquivos não rastreados.
2. Leia regras de revisão do repositório, quando existirem: `AGENTS.md`, `CLAUDE.md` e `.github/copilot-instructions.md` (elas têm precedência sobre o checklist padrão em caso de conflito).
3. Para cada arquivo alterado:
   - Histórico recente: `git log --oneline -20 -- <arquivo>`.
   - Marque arquivos com commits recentes contendo `fix`, `bug`, `hotfix`, `revert`, `rollback` ou `patch` como **área de bugfix recente**.
   - Busque consumidores reversos (quem importa o módulo/arquivo alterado, incluindo arquivos JSON/config importados) usando busca de texto no repositório, ignorando diretórios de dependências/build.
4. Detecte símbolos, exports ou chaves de configuração removidos no diff (`^-`) e verifique se restaram consumidores órfãos no repositório.
5. Identifique arquivos adjacentes potencialmente afetados (tipos/contratos, testes correspondentes, rotas, DI).

### Estágio 2 — Seleção inteligente de arquivos

Objetivo: escolher até **15 arquivos adicionais** além do diff com justificativa concreta (sem especulação):

1. **P0 automático**: consumidores órfãos de exports/chaves removidos e consumidores diretos de contratos/interfaces alterados.
2. **Promoção de risco**: arquivos em **área de bugfix recente** sobem um nível de prioridade (`P2 → P1`, `P3 → P2`).
3. Preencha o orçamento restante por prioridade: `P0` contratos/tipos → `P1` dependências diretas → `P2` regras de negócio/validadores → `P3` utilitários compartilhados → `P4` testes dos módulos alterados → `P5` rotas/configuração.
4. Para arquivos com mais de 500 linhas, leia apenas os trechos relevantes. Ignore lockfiles, arquivos gerados e changelogs.

### Estágio 3 — Revisão profunda

1. Aplique o checklist núcleo em [references/review-checklist.md](references/review-checklist.md) (somado às regras locais do Estágio 1).
2. Se o repositório for React Native / Expo, carregue também [references/stacks/react-native.md](references/stacks/react-native.md).
3. **Code judo**: em mudanças estruturais relevantes, avalie se uma reorganização preserva o comportamento eliminando branches, helpers ou camadas inteiras. Sinalize explicitamente quando a simplificação valer a pena.
4. **Omissões explícitas**: achados levantados nos estágios anteriores e descartados após leitura de contexto vão na seção compacta `Descartados` com a razão objetiva.
5. Para cada achado mantido, classifique a severidade:
   - `CRITICAL`: perda de dados, vulnerabilidade explorável, crash em produção ou fluxo principal quebrado (bloqueia merge).
   - `HIGH`: bug provável em produção, regressão relevante de performance ou contrato quebrado (bloqueia merge).
   - `MEDIUM`: bug de edge case, validação faltante ou padrão problemático (comentário).
   - `LOW` / `SUGGESTION`: melhoria pontual ou alternativa arquitetural (comentário).
6. Formate a resposta no idioma do usuário seguindo [references/response-format.md](references/response-format.md). Agrupe achados com a mesma causa raiz e mantenha no máximo ~15 achados principais.

### Geração de testes (`--write-tests`, opt-in)

Execute somente se `--write-tests` ou pedido explícito do usuário for fornecido e houver bugs/regressões confirmados:

1. Descubra a convenção e o runner de testes do projeto (`pytest`, `vitest`, `jest`, `go test`, `cargo test`, `rspec`, etc.) pelos arquivos existentes.
2. Crie ou adicione casos concisos (< 30 linhas por caso) que exponham o comportamento defeituoso, comentando qual bug o teste prova.
3. **Execute o teste imediatamente** com o runner do projeto. Um teste que passa contra o código atual não prova o bug — revise-o antes de reportar.
4. Liste cada arquivo criado e o resultado real da execução (`FAIL` = bug confirmado) na seção `Testes Criados`.

### Estágio 4 — Postagem no PR do GitHub (`--post`, opt-in)

Execute somente se `--post` for solicitado explicitamente e a entrada for um PR do GitHub:

1. Confirme repositório e SHA do PR. Use `gh pr diff <N> -R <owner/repo> | python3 <skill-dir>/scripts/diff_line_resolver.py --format json` (`<skill-dir>` contém este SKILL.md). Só ancore comentários nas linhas retornadas.
2. Siga [o formato de publicação](references/pr-comment-format.md). Use COMMENT por padrão; REQUEST_CHANGES para HIGH/CRITICAL e APPROVE apenas com autorização explícita e revisão completa sem achados. Em PR próprio, sempre COMMENT.
3. Reconfira o SHA; se mudou, revise novamente. Envie `commit_id`, `event`, `body` e `comments` via `gh api repos/<owner/repo>/pulls/<N>/reviews --method POST --input <arquivo-temporário>`.

## Postura de revisão

- **Baseado em evidência**: toda afirmação referencia `arquivo:linha` verificado; nunca invente contexto fora do código ou do histórico.
- **Sóbrio e acionável**: dispense elogios genéricos; cada achado inclui impacto real e correção concreta sem introduzir regressão secundária.
- **Foco no escopo**: não sugira reescritas fora do escopo do diff nem repita o mesmo achado em vários arquivos sem valor adicional.
