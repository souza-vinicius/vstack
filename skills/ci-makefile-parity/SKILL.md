---
name: ci-makefile-parity
description: Mantém o pipeline de CI como uma camada fina sobre o Makefile, em qualquer provedor (CircleCI, GitHub Actions, GitLab CI ou outro). Cada check tem uma definição só, o alvo make, que roda igual no CI e na máquina local, e um teste de paridade impede que os dois divirjam. Use ao converter jobs de CI em alvos make; ao criar, mudar ou remover um job, step ou alvo de CI; ao acompanhar o resultado do CI de um PR ou commit (checks vermelhos, pendentes ou que não rodaram); e quando o CI estiver sem créditos, desativado, sem runner ou fora do ar. Nesse último caso, valide com os alvos make locais equivalentes.
---

# CI como Makefile

## Objetivos

1. **Uma definição por check.** O comando, as flags e a ordem de um check ficam na receita do
   alvo make. O config do CI chama o alvo e nunca repete o comando.
2. **Paridade.** Rodar o alvo localmente dá o mesmo veredito que o job no CI: mesmas flags, mesma
   base de comparação e mesmas versões de ferramenta.
3. **CI fino.** O provedor faz só o que só ele pode fazer: checkout, triggers e filtros de
   caminho, instalação do toolchain, cache, serviços, segredos, matriz, paralelismo e publicação
   de relatórios e artefatos.
4. **Validação que não depende do provedor.** Sem créditos, desativado ou fora do ar, o projeto
   continua validável com `make`.
5. **Divergência pega por teste, não por revisão.** Um teste falha quando um step de validação
   foge do Makefile ou quando um alvo deixa de reproduzir o job.

## Arquitetura do Makefile

Organize o Makefile em camadas. Os nomes abaixo são exemplos. Descubra os do repositório com
`make help`, no cabeçalho do Makefile e nos comentários `##` de cada alvo, e siga o padrão que
já existe.

| Camada | Contém | Regras |
|---|---|---|
| Configuração | diretórios, versões fixadas de ferramentas, portas, URLs | `VAR ?= default`, que o CI sobrescreve por ambiente ou linha de comando. Nada roda no parse (sem `$(shell ...)` caro) |
| Helpers | macros para esperar uma porta, exigir porta livre, isolar recursos por checkout e recusar `-j` | cada macro tem um teste de comportamento que a roda pelo próprio make |
| Checks atômicos | um alvo por step de validação do CI (`<área>-<check>`) | roda da raiz, não lê variáveis do provedor e falha com código diferente de zero |
| Jobs | um alvo por job do CI (`ci-<job>`) | encadeia os atômicos na ordem do job |
| Perfis | agregadores por ambiente: rápido (sem serviços), completo (Docker, browser, SDK) e PR (contexto de um PR aberto) | o perfil rápido nunca alcança alvos do completo; agregadores recusam `-j` |
| Adaptadores | o que depende do contexto do provedor: número do PR, draft, body, variáveis do provedor | ficam fora dos perfis locais; sem a entrada, falham alto em vez de pular |

O perfil PR costuma ser um script que confere as pré-condições (PR aberto, árvore limpa, `HEAD`
igual ao head do PR), fixa a base pelo SHA, roda o perfil completo e os adaptadores e relê o PR
no fim. Os detalhes e os padrões de receita estão em
[references/arquitetura.md](references/arquitetura.md).

## Inventário

Da raiz do repositório, com `<skill-dir>` sendo o diretório deste `SKILL.md`:

```bash
uv run --no-project --with pyyaml python <skill-dir>/scripts/audit_ci_make.py
# sem uv (com PyYAML instalado):
python3 <skill-dir>/scripts/audit_ci_make.py
# opções: --provider circleci|github|gitlab   --workflow <nome>   --makefile <arquivo> (repetível)
```

O script detecta o provedor pelos arquivos de config. Para cada job, ele mostra:

- `FAIL`: o alvo não existe ou falta no `.PHONY`, o step `make` roda fora da raiz, ou o filtro
  de caminho do job não casa o Makefile, de modo que uma mudança de receita não dispararia o job.
- `CANDIDATE`: um step que não chama make. É instalação de toolchain ou um check a converter.
- `INFO`: algo que o script não consegue verificar, como filtro de caminho dentro do job,
  workflow reutilizável, `make -C` ou `extends`.

## Fluxo A: acompanhar o resultado do CI

1. Leia o status dos checks do PR ou do commit com a ferramenta que o host oferece (ferramentas
   de PR ou CLI do provedor). Para esperar, use o mecanismo do host em vez de um loop de polling.
2. Classifique cada vermelho:
   - **falha de check**: o job rodou e o comando do check falhou;
   - **falha do provedor**: todos os jobs falham em segundos ou nem iniciam, o gate inicial falha
     sem log de check, aparece mensagem de créditos, cota, billing ou limite de gasto, ou não há
     runner. Os sinais por provedor estão em [references/provedores.md](references/provedores.md).
3. **Falha de check:** ache o alvo que o step chama, reproduza localmente com o mesmo alvo e a
   mesma base de comparação, corrija o código ou a receita e rode o alvo de novo antes do push.
   Não corrija mexendo só no config do CI.
4. **Falha do provedor:** siga o fluxo B. Não fique re-executando o pipeline.

## Fluxo B: CI sem créditos, desativado ou fora do ar

1. Confirme que o problema é do provedor e não de um check (fluxo A, passo 2).
2. Rode os perfis locais do mais barato ao mais caro: rápido, depois completo (se houver Docker,
   browser e SDK) e, com um PR aberto, o perfil PR. Use `-k` para coletar todas as falhas e nunca
   `-j`.
3. Compare com a mesma base que o CI usaria. Num PR empilhado, essa base é a base do PR, não a
   branch principal.
4. Reporte como validação local: o que passou, o que não tem equivalente local e o que precisa de
   um ambiente que você não tem. Nunca diga que o CI ficou verde.
5. Se a mudança é no próprio pipeline, deixe registrado que a primeira execução real, quando o
   provedor voltar, é a validação definitiva.

## Fluxo C: converter um job

1. **Classifique cada step.** Validação (lint, teste, scan, gate, servidor efêmero e espera de
   porta) vai para o Makefile. Checkout, filtro, instalação, cache, serviço, segredo e artefato
   ficam no config.
2. **Teste primeiro.** Mapeie o job para o alvo no teste de paridade e fixe as flags do comando
   atual num teste de fragmento. Rode e veja falhar.
3. **Escreva a receita copiando o comando do CI flag por flag.** Uma flag diferente já é
   divergência e dá falso verde local.
4. **Um alvo por step quando o job intercala cache ou artefato entre comandos.** Crie também um
   alvo de job que encadeie os granulares para uso local. Um alvo que só faz sentido no CI fica
   fora do encadeamento, com um comentário explicando o motivo.
5. **Troque o step pela chamada `make <alvo>` a partir da raiz,** sem diretório de trabalho.
   Mantenha nome, condição e ambiente do step. Um valor que o CI fornece de outro jeito (porta do
   container de serviço, por exemplo) vai como override na linha do make. Se o alvo agora faz o
   que vários steps faziam (buscar a base, subir e derrubar um servidor), apague os steps que
   sobraram.
6. **Inclua o Makefile (e os `.mk` incluídos) no filtro de caminho do job.** Sem isso, um PR que
   muda só a receita passa verde sem rodar o job.
7. **Atualize os testes que verificavam o comando cru no config.** Eles passam a verificar a
   chamada do alvo no config e o comando na receita.
8. **Ligue o alvo ao perfil certo,** declare-o no `.PHONY` e escreva a ajuda depois de `##`.
9. **Atualize a documentação** dos perfis e a lista de comandos de uso diário (o `AGENTS.md` ou
   equivalente).

## Fluxo D: adicionar ou mudar um check

Escreva o alvo primeiro e só depois o step no config. Para mudar as flags de um check, mude a
receita e o teste de fragmento, nunca o config. Ao renomear um alvo ou um step, atualize as
listas de exceção do teste de paridade.

## Teste de paridade

Se o repositório ainda não tem um, crie-o junto com a primeira conversão. Encontre o existente
procurando nos testes pelo caminho do config do CI. O desenho (o que ele verifica, as listas de
exceção e como testar macros) está em
[references/teste-de-paridade.md](references/teste-de-paridade.md).

## Verificar

1. `make -n <alvo>` mostra a expansão sem executar. Confira as flags e as variáveis.
2. Rode o teste de paridade e todos os testes que leem o config do CI.
3. Rode de verdade pelo menos os alvos que mudaram.
4. Rode o script de inventário, que deve terminar sem `FAIL` novo.
5. Rode o validador de config do provedor, se houver CLI instalada.
6. Antes do PR, rode o perfil rápido, ou o perfil PR quando o PR já estiver aberto.

## Armadilhas

Cada uma tem o motivo e a receita em [references/arquitetura.md](references/arquitetura.md):

- **Variáveis acopladas.** Portas de teste ligadas às variáveis do ambiente de dev fizeram a suíte
  de integração usar o banco de dev e apagar esse banco. Use portas e projetos dedicados.
- **`localhost` em host IPv6.** Ele resolve para `::1` primeiro. Use `127.0.0.1`.
- **Esperas que travam.** O macOS não tem `timeout`, e `/dev/tcp` do bash não tem timeout de
  conexão. Espere a porta com um probe que tenha timeout.
- **Check que pula em silêncio.** Um check que precisa de PR e não recebe o PR dá falso verde.
  Faça-o falhar alto.
- **`make -j` nos agregadores.** Passos que dividem estado (relatório de cobertura, cache de
  build) correm em paralelo e corrompem o resultado.
- **Relatórios fora do `.gitignore`.** Um relatório que um gate grava no repositório aparece como
  arquivo não rastreado e quebra o perfil PR.
- **`-e` no shell das receitas.** Um scanner que sai com 1 por ter findings mata a receita antes
  de ela capturar o status.
