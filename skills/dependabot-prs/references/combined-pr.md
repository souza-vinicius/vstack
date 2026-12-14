# PR combinado

Aplica **todas** as atualizações abertas do Dependabot numa branch nova, valida o app de verdade, elimina só o que impede um app sadio e abre **um** PR que fecha os originais no merge. Não espera OK para o push. A skill nunca aprova, e só faz merge com autorização explícita (`merge-and-resume.md` §1).

## Conteúdo
1. Conjunto inicial
2. Baseline da base
3. Montar a branch
3a. Alinhar versões fixadas fora do lockfile
4. Validar
5. Eliminar até achar um conjunto sadio
6. Abrir o PR
7. Depois de abrir

## 1. Conjunto inicial

Comece com todos os PRs do inventário (`inventory.py --format json > inventory.json`). Só ficam de fora antes de testar:
- PRs em `draft`.
- PRs cujo alvo não é a branch padrão (o `Closes #N` só funciona no merge na branch padrão).
- PRs de um PR combinado anterior ainda aberto: se houver (`gh pr list --search "head:deps/combined"`), reporte ao usuário em vez de abrir outro.

Risco alto não exclui ninguém: o build decide. A revisão de changelog (`changelog-review.md`) dos `medium`/`high` serve para achar o culpado quando algo quebra e para avisar no PR sobre mudanças de comportamento que compilam mas mudam o runtime. A exceção é o que a validação local não pega: se o changelog exige um runtime que produção não tem (Node, Python, JDK, OS mínimo) ou muda um comportamento que o código comprovadamente usa, elimine essa atualização (seção 5) com o motivo.

## 2. Baseline da base

Antes de aplicar qualquer atualização, rode na base (`git switch --detach origin/<base>`) a mesma validação da seção 4. Anote o que já falha nela: essas falhas não contam contra as atualizações e não justificam eliminar nada. Se a base não builda ou não sobe, pare e reporte; sem baseline sadio não dá para atribuir falhas.

## 3. Montar a branch

```bash
git fetch origin <base>
git switch -c deps/combined-$(date +%Y-%m-%d) origin/<base>
```

Agrupe por `ecosystem:dir`, do menor para o maior risco. Para cada PR:

```bash
git fetch origin <headRefName>
git merge --no-ff --no-edit origin/<headRefName>
```

Em conflito:
- **Manifest** (`package.json`, `pyproject.toml`, `build.gradle.kts`, `libs.versions.toml`, workflows): mantenha os bumps de todos os lados.
- **Lockfile**: não edite à mão. Fique com um dos lados (`git checkout --theirs <lockfile>`), regenere com o comando do ecossistema (`fixing-prs.md` §4) e confira o diff.
- Depois: `git add` e `git commit --no-edit`.

Se o repositório exige histórico linear, troque o merge por cherry-pick dos commits do Dependabot (`git cherry-pick origin/<base>..origin/<headRefName>`). Siga o padrão de mensagens do histórico (`git log --oneline -20`).

## 3a. Alinhar versões fixadas fora do lockfile

O Dependabot atualiza manifest e lockfile, mas não vê outros lugares que fixam a mesma versão. O CI do PR original pode estar vermelho só por isso. Para cada atualização, depois dos merges:

- **Overrides da raiz:** `overrides` (npm), `resolutions` (yarn), `pnpm.overrides`, `constraints.txt`, `dependencyOverrides`. Se fixam o pacote numa versão exata, suba para a nova. Alguns repositórios têm um check de sincronia (ex.: `check-overrides-sync`): rode-o.
- **Testes e configs que citam a versão:** testes de contrato ou de pins, snapshots, tags de imagem Docker, versões em workflows.
  ```bash
  rg -nF '<versão antiga>' --glob '!*lock*' --glob '!**/node_modules/**' --glob '!CHANGELOG*'
  ```
  Atualize só o que se refere ao pacote. Coincidência de número em outro pacote não conta.
- **Pisos de runtime** (`engines`, `requires-python`, imagem base do Docker, versão de Node/Python do CI): se o changelog sobe o mínimo, alinhe todos os lugares que o repositório documenta. Se a produção não puder subir, elimine a atualização (§5).

Cada alinhamento é um commit próprio (`chore(deps): alinha <onde> a <pacote> <versão>`) e entra em **Ajustes de código** no corpo do PR.

## 4. Validar

Descubra os comandos no próprio repositório (AGENTS.md, CONTRIBUTING, README, Makefile, scripts do `package.json`, `docker-compose*.yml`, config de CI) e rode, em ordem, parando no primeiro nível que falhar:

1. **Install limpo** de cada ecossistema tocado (lockfile congelado: `npm ci`, `uv sync --frozen` etc.).
2. **Build, lint, typecheck e testes** dos pacotes tocados, como o CI roda.
2a. **Gates de política de dependências** que o CI roda: idade mínima de release, sincronia de overrides, licenças, auditoria. Rode-os no mesmo modo do CI (em geral, diff contra a base). Se o repositório tem uma política de idade mínima (doc, `minimumReleaseAge` do Renovate, script) mas não tem checker, use `<skill-dir>/scripts/release_age.py --inventory inventory.json --min-age <dias>`. O checker do repositório manda: ele também vê dependências transitivas que o script não vê.
3. **App sobe e passa num teste rápido**: suba os serviços (ex.: `docker compose up -d --build`, ou os scripts `dev`/`start`), espere ficarem saudáveis e confira, por exemplo, healthcheck da API, página principal renderizando sem erro no console e logs sem exceção no boot. Derrube tudo no fim.
4. **Skill de QA do repositório**, se existir (`.factory/skills/`, `.agents/skills/`, `docs/skills/`, ou citada no AGENTS.md): rode só os fluxos que as atualizações podem afetar, como a skill orienta.
5. **Build mobile** (iOS/Android) quando o repositório tiver apps nativos e as atualizações tocarem `gradle`, `swift`, `cocoapods` ou dependências que eles compartilham. Siga a logística de simulador/emulador do repositório.

Compare com o baseline: só falha nova conta. Quando um nível não puder rodar localmente (sem simulador, sem secret, serviço externo indisponível), registre como **não executado** e por quê; nunca reporte como aprovado.

## 5. Eliminar até achar um conjunto sadio

A unidade de eliminação é a **atualização** (ou a família que precisa subir junta: `@sentry/*`, `next` + `eslint-config-next`, `@typescript-eslint/*`, `kotlinx-coroutines-*`), não o PR inteiro.

Laço:
1. Leia o erro. Se ele aponta um pacote (stack trace, mensagem de tipo, peer dependency, changelog com breaking change correspondente), esse é o suspeito.
2. Sem suspeito claro, divida as atualizações restantes do ecossistema que falhou ao meio, remova uma metade e valide; repita na metade culpada (bisseção).
3. Antes de eliminar, tente o ajuste de código se for pequeno e óbvio (renomeação de API, opção nova obrigatória). Ajuste grande ou incerto: elimine.
4. Para remover uma atualização: volte a versão dela no manifest para a da base, regenere o lockfile, confira o diff e faça um commit `chore(deps): mantém <pacote> em <versão> (<motivo curto>)`. PR inteiro sem nada aproveitável: `git revert -m 1 <merge-commit>`.
5. Revalide a partir do nível que falhou e, no fim, rode a validação completa uma vez no conjunto final.

**Idade mínima de release** não precisa de bisseção: o gate já aponta a versão. Elimine a atualização que a traz (para uma transitiva, a atualização direta que a puxou) e calcule a data de maturidade (publicação + idade mínima; `scripts/release_age.py` mostra as duas). Essa data alimenta a retomada agendada (`merge-and-resume.md` §2). Não troque por uma versão intermediária mais velha: o PR do Dependabot continua apontando para a nova, e o merge parcial deixaria os dois desalinhados.

Registre cada eliminação com o motivo (erro resumido, `arquivo:linha` ou log; para idade, `publicada em AAAA-MM-DD, amadurece em AAAA-MM-DD`). Se nada sobreviver, não abra PR; reporte.

## 6. Abrir o PR

Confira antes as regras do repositório: template de PR em `.github/PULL_REQUEST_TEMPLATE*`, convenção de título/commit, gates de política de dependências (idade mínima de release, verificação de lockfile).

Gere o corpo com o script, que só emite `Closes #N` para PRs cujas atualizações entraram **todas**:

```bash
python3 <skill-dir>/scripts/combined_body.py --inventory inventory.json \
  --include 615,617,624 \
  --drop "624:@sentry/core=quebra o build: <erro resumido>" \
  --skip "618=<motivo>" \
  --extra notas.md > body.md
```

- `--include`: PRs mergeados na branch.
- `--drop PR:pacote=motivo`: atualização removida de um PR incluído. Esse PR fica **sem** `Closes` e continua aberto; depois do merge, o Dependabot o atualiza só com o que faltou.
- `--skip PR=motivo`: PR que não entrou.
- `--extra`: markdown com **Ajustes de código** (arquivo e breaking change que motivou), **Avisos de comportamento** dos majors e **Validação** (cada nível da seção 4: comando e resultado, ou não executado e por quê).

Nunca acrescente `Closes` à mão para PR parcial ou fora do conjunto: fechar um PR do Dependabot sem merge o faz tratar aquela versão como recusada.

Se o repositório tem template de PR, encaixe o conteúdo gerado nas seções dele em vez de substituí-lo. Depois:

```bash
git push -u origin HEAD
gh pr create --base <base> --title "chore(deps): combina <N> atualizações do Dependabot" --body-file body.md
```

Hooks de push (`pre-push`, Husky, `.githooks/`) são validação: deixe-os rodar. Se um hook falhar só com falhas que o baseline (§2) já mostrou, idênticas na base, faça o push com `--no-verify`, explique no corpo do PR (seção **Validação**) e no relatório. Qualquer falha nova se conserta antes do push.

## 7. Depois de abrir

- Comente em cada PR original: `Incluído no #<combinado>.` ou, se parcial, `Incluído parcialmente no #<combinado>; <pacote> ficou de fora: <motivo>.`
- Não feche nenhum PR diretamente: os `Closes #N` fecham os substituídos no merge do combinado.
- Merge: só com autorização explícita do usuário, seguindo `merge-and-resume.md` §1. Sem ela, o relatório entrega o comando.
- Atualizações eliminadas por idade de release: agende a retomada (`merge-and-resume.md` §2), com ou sem merge.
- Acompanhe o CI do combinado (`gh pr checks <N> --watch`). Falha nova que não apareceu localmente: trate como na seção 5, com push na mesma branch, e regenere o corpo com o script (`gh pr edit <N> --body-file body.md`) para os `Closes` refletirem o conjunto atual.
- Se a base andar antes do merge, refaça a branch a partir da base atual em vez de empilhar merges.
