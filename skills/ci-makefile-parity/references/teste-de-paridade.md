# Teste de paridade Makefile ↔ CI

Um teste que trava a divergência entre o config do CI e o Makefile. Escreva-o no runner de testes
que o repositório já usa (pytest, vitest, outro). Os exemplos estão em Python.

## Sumário

1. [O que verificar](#o-que-verificar)
2. [Tabelas de mapeamento e exceção](#tabelas-de-mapeamento-e-exceção)
3. [Helpers](#helpers)
4. [Atualizar um teste que verificava o comando cru](#atualizar-um-teste-que-verificava-o-comando-cru)
5. [Testar uma macro pelo próprio make](#testar-uma-macro-pelo-próprio-make)
6. [Limites](#limites)

## O que verificar

| Verificação | Pega |
|---|---|
| Todo job do workflow de PR está no mapa job → alvo ou na lista dos sem equivalente local | job novo sem alvo |
| Todo alvo mapeado existe como regra no Makefile | alvo renomeado ou removido |
| Todo step de validação de um job não isento começa com `make ` e não define diretório de trabalho | comando novo escrito direto no config |
| Cada entrada da lista de exceções de steps corresponde a um step real | lista de exceções desatualizada |
| O perfil completo alcança, de forma transitiva, todos os alvos mapeados, exceto os adaptadores de PR | job que não roda localmente |
| O perfil rápido não alcança nenhum alvo que precisa de serviço, browser, SDK ou PR | perfil rápido que passa a exigir Docker |
| Todo alvo novo está no `.PHONY` | alvo que deixa de rodar quando existe um arquivo com o mesmo nome |
| Testes de fragmento: as flags que o CI usava aparecem na receita | flag perdida na conversão |
| A guarda serial é a primeira linha de cada agregador | `make -j` volta a correr |
| Um adaptador de PR sem entrada falha (`make pr-lint` sem `PR` sai com código diferente de zero e cita `PR=`) | falso verde por pulo silencioso |
| O filtro de caminho de todo job que roda make casa o Makefile (o script de inventário já confere isso) | mudança de receita que não dispara o job |

## Tabelas de mapeamento e exceção

```python
CI_JOB_TARGETS = {"backend": "ci-backend", "frontend": "ci-frontend", "integration": "ci-integration"}
NOT_LOCAL = {"draft-gate"}                    # job sem equivalente local, por design
FULL_ONLY_TARGETS = {"ci-integration", "e2e"}  # proibidos no perfil rápido
STEP_EXEMPT_JOBS = {"pr-lint"}                 # adaptadores do contexto do provedor
STEP_ALLOWLIST = {("frontend", "npm ci")}      # (job, nome do step): só bootstrap
```

- Toda exceção leva um comentário com o motivo. Validação não entra no allowlist: um step que
  falha o teste vira alvo no Makefile.
- O allowlist é identificado por (job, nome do step). Renomear o step exige mudar a tabela, e uma
  entrada sem step correspondente falha o teste, assim a lista não apodrece.
- Leia os steps do config como YAML. Um step em forma curta (`run: cmd`, em vez de mapa) que não
  pode ser auditado conta como falha.

## Helpers

```python
RULE = re.compile(r"^([A-Za-z0-9_-]+)\s*:(?![=])\s*(.*)$")

def rules(text):           # alvo -> pré-requisitos (só a linha da regra)
    return {m[1]: m[2].split("##", 1)[0].split() for l in text.splitlines() if (m := RULE.match(l))}

def closure(rules, roots): # fecho transitivo dos pré-requisitos
    seen, stack = set(), list(roots)
    while stack:
        node = stack.pop()
        if node not in seen:
            seen.add(node)
            stack += rules.get(node, [])
    return seen

def recipe(text, target):  # da linha da regra até a primeira linha em branco
    return text.split(f"\n{target}:", 1)[1].split("\n\n", 1)[0]
```

- `rules` só vê pré-requisitos na linha da regra. Proíba continuação (`\`) nas regras de
  agregadores, ou o fecho transitivo erra.
- `recipe` termina na primeira linha em branco. Não deixe linha em branco dentro de uma receita.
  Como a ajuda `## ...` faz parte da primeira linha, um fragmento que poderia aparecer na ajuda
  deve ser procurado só nas linhas que começam com tab.
- Para macros (`nome = ...` com continuações), escreva um helper que junte as linhas terminadas em
  `\`.

## Atualizar um teste que verificava o comando cru

Testes de outras áreas costumam verificar que o config contém um comando ("o CI roda o gate de
segredos"). Depois da conversão, cada um verifica duas coisas: o config chama o alvo, e a receita
contém o comando. Mantenha as verificações negativas ("nunca `scan --baseline`") nos dois lugares.

```python
config = (ROOT / CI_CONFIG).read_text(encoding="utf-8")
assert "make backend-deps-check" in config
body = recipe((ROOT / "Makefile").read_text(encoding="utf-8"), "backend-deps-check")
assert "uv run deptry ." in body
```

Se a receita usa variáveis de diretório (`$(SCRIPTS_DIR)`), normalize antes de comparar e ignore
as linhas de comentário. Encontre esses testes procurando o caminho do config do CI nos testes
(`grep -rl` no diretório de testes).

## Testar uma macro pelo próprio make

Para testar comportamento, e não só texto, extraia a definição da macro, escreva um Makefile
temporário com o mesmo `SHELL` e chame `make -f <arquivo> <alvo>` por `subprocess`:

- `wait_tcp`: contra uma porta fechada (deve falhar rápido, com uma mensagem clara) e contra um
  listener que aceita conexões (deve passar);
- `assert_serial`: rode `make -n` sem `-j`, com atribuições que contêm `-j` ou `jobserver` no
  valor (deve passar), e com `-j`, `-j4`, `--jobs` e `-kj` (deve falhar com `***`);
- hash do projeto: num diretório com apóstrofo no nome, o sufixo deve continuar não vazio e
  válido.

## Limites

- O teste compara texto. Imagem, versão de runtime e variáveis do container só aparecem rodando o
  alvo de verdade, e a primeira execução real no provedor é a validação final de uma mudança de
  pipeline.
- Workflows fora do de PR (nightly, manual, release) ficam fora do teste até serem convertidos.
  Ao converter um deles, estenda o teste para ele.
- Filtros de caminho dentro de um job (uma action de filtro, por exemplo) não aparecem no YAML
  como padrão de arquivo. Confira esses à mão.
