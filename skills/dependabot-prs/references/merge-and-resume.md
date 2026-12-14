# Merge, retomada agendada e retomada

## Conteúdo
1. Merge do PR combinado (só com autorização)
2. Agendar a retomada dos parciais
3. Executar a retomada

## 1. Merge do PR combinado (só com autorização)

A autorização tem de estar no pedido do usuário, com palavras dele ("mergeia", "pode fazer merge", "merge se o CI passar"). "Junta", "unifica", "garante que funciona" ou "deixa pronto" não autorizam: nesses casos, pare no PR aberto e entregue o comando pronto no relatório. Na dúvida, não mergeie. Um merge desfeito custa um revert público em `main`, enquanto esperar o usuário custa só um comando.

1. **Espere o CI do PR combinado** com o mecanismo do harness para acompanhar PRs, se existir; senão, use `gh pr checks <N> --watch`. Falha nova: trate como em `combined-pr.md` §5 (push na mesma branch, corpo regenerado) e espere de novo. Não mergeie com check obrigatório pendente ou vermelho, nem se a falha "parece flaky": reexecute uma vez e, se repetir, trate como real.
2. **Confira se o merge é permitido sem contornar nada:**
   ```bash
   gh pr view <N> --json mergeStateStatus,reviewDecision,mergeable
   ```
   `reviewDecision = REVIEW_REQUIRED`/`CHANGES_REQUESTED` ou `mergeStateStatus = BLOCKED` significam que falta algo que só uma pessoa resolve. Pare e reporte. Nunca use `--admin`.
3. **Escolha o método do repositório:** a convenção do histórico (`git log --oneline origin/<base> -20`), o que o repositório permite (`gh repo view --json squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed`) e o que o AGENTS.md/CONTRIBUTING mandam. Sem convenção clara, use squash.
   ```bash
   gh pr merge <N> --squash --delete-branch
   ```
4. **Confira o efeito:**
   - Cada `Closes #N` do corpo fechou (`gh pr view <N> --json state`). Se um PR incluído por completo continuar aberto (ex.: a base não é a branch padrão), comente `@dependabot rebase` nele: o Dependabot vê que a versão já está na base e fecha o PR sozinho. Não feche à mão.
   - Os PRs parciais continuam abertos, de propósito.
   - Registre o commit do merge para o relatório.

## 2. Agendar a retomada dos parciais

Vale só para atualizações que ficaram de fora **por idade mínima de release**: elas vão passar no gate sozinhas, numa data conhecida. As eliminadas por quebra não ganham retomada.

1. **Data:** a maior data de maturidade entre as eliminadas por idade (publicação + idade mínima; `scripts/release_age.py` calcula), mais um dia de margem para fuso e propagação do registro. Se a política do repositório usa dias corridos em UTC, conte em UTC.
2. **Ferramenta:** use um agendador que sobreviva ao fim da sessão (ex.: `schedule_task` do T3, a skill `schedule` do Claude Code, routines e crons do harness). Um cron que só vive enquanto a sessão está aberta não serve. Antes, liste as tarefas agendadas e atualize uma retomada que já exista para os mesmos PRs, em vez de criar outra.
3. **Prompt da tarefa**, autocontido, porque quem executa não terá esta conversa:
   ```
   Retomada agendada (criada em <data>) da skill dependabot-prs no repositório <OWNER/NAME> (<caminho local, se houver>), base <base>.
   PRs parciais por idade mínima de release (<N> dias):
   - #<N>: <pacote> <versão> publicado em <data>, amadurece em <data>
   Siga references/merge-and-resume.md §3 da skill.
   Merge: <autorizado pelo pedido original: "<citação>" | NÃO autorizado; entregar o comando ao usuário>.
   ```
   A linha de merge copia a autorização do pedido original. Se ele não autorizava merge, a retomada também não autoriza.
4. **Sem agendador disponível:** não improvise com `sleep` ou loops. Informe no relatório a data e o prompt acima para o usuário agendar ou colar depois.

## 3. Executar a retomada

1. **Releia o estado:** `inventory.py --format json` e a política do repositório. Um PR parcial pode ter mudado: o Dependabot pode ter feito rebase (o PR agora só contém o que faltou), trocado por versão mais nova (outro PR, o antigo fecha como substituído) ou o usuário pode ter agido.
2. **Recheque a idade** de cada versão com o checker do repositório (mesmo modo do CI) ou com `scripts/release_age.py`. Ainda nova, por exemplo porque o Dependabot subiu para uma versão mais recente: reagende (§2) para a nova data e pare.
3. **Faça o CI rodar sobre a base atual:** PR `BEHIND`/`DIRTY`, ou com o check de idade vermelho de antes da maturidade, recebe um `@dependabot rebase`, uma vez. O rebase também remove do PR os bumps que já entraram pelo combinado.
4. **Depois:**
   - Vários PRs abertos (parciais e PRs novos do Dependabot): rode o fluxo normal do passo 4 do SKILL.md.
   - Um único PR com CI verde: mergeie só se a tarefa trouxer autorização de merge (§1, com o PR do Dependabot no lugar do combinado); senão, recomende `gh pr merge <N> --squash`.
   - CI ainda rodando e a sessão não pode esperar: reporte o estado e o próximo passo. Não reagende só para esperar CI.
   - CI vermelho por motivo real: trate como `fixing-prs.md` §3.
5. **Relatório:** o mesmo formato do SKILL.md, com a origem "retomada agendada de <data>".
