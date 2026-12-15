# Response Format

Use esta estrutura para a saída no chat. Adapte o idioma dos textos ao idioma do usuário, mantendo os rótulos de severidade em maiúsculas (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `SUGGESTION`).

---

## Resumo Executivo

| Dimensão | Valor |
| --- | --- |
| **Risco geral** | `CRITICAL` \| `HIGH` \| `MEDIUM` \| `LOW` |
| **Arquivos no diff** | N |
| **Arquivos de contexto analisados** | M — *(listar abaixo)* |
| **Problemas encontrados** | X critical, Y high, Z medium, W low, V suggestions |
| **Testes criados** | N *(omitir linha se `--write-tests` não foi usado)* |

**Arquivos adicionados ao contexto:**
- `path/to/file.ext` — motivo (ex.: contrato consumido, consumidor reverso, área de bugfix recente)

> Parágrafo de 2–3 frases sintetizando o que o PR/diff faz, o principal risco técnico e a recomendação geral (aprovar, request changes ou bloquear merge).

---

## Problemas Encontrados

Ordene por severidade (`CRITICAL` primeiro), depois por impacto.

### Para `CRITICAL` e `HIGH` — formato expandido

~~~~markdown
### [CRITICAL] Título curto e descritivo

**Problema**: Descrição técnica objetiva ancorada no código.
**Localização**: `path/to/file.ext#L42-L58`
**Impacto**: Cenário concreto de produção se não for corrigido.
**Recomendação**: Correção específica e completa.

**Código atual**:
```<lang>
// trecho problemático
```

**Código sugerido**:
```<lang>
// correção proposta
```

**Teste sugerido** *(ou referência ao arquivo em `Testes Criados` se `--write-tests` foi usado)*:
```<lang>
// teste mínimo que expõe o defeito
```
~~~~

### Para `MEDIUM` — formato médio

~~~~markdown
### [MEDIUM] Título

**Problema**: Descrição em 1–2 frases (`path/to/file.ext#L42`).
**Impacto**: Por que importa.
**Recomendação**: Como resolver de forma objetiva.
~~~~

### Para `LOW` e `SUGGESTION` — formato compacto

~~~~markdown
### [LOW] Título
Descrição em 1 frase (`path/to/file.ext#L42`) → Recomendação em 1 frase.
~~~~

---

## Testes Criados

*(Incluir somente quando `--write-tests` foi usado e arquivos foram escritos no workspace.)*

- `path/to/test_file` — expõe bug X (`FAIL` confirmado contra o código atual)

---

## Observações Arquiteturais e Code Judo

*(Incluir somente quando houver concern arquitetural real ou oportunidade concreta de simplificação estrutural.)*

- Qual padrão está ameaçado ou qual simplificação elimina complexidade
- Evidência concreta (`arquivo:linha`)
- Impacto a médio/longo prazo e caminho sugerido

---

## Descartados

*(Incluir somente quando achados levantados nos Estágios 1–2 foram deliberadamente omitidos após confirmação no contexto.)*

- `path/to/file.ext` — resumo em 1 frase → motivo do descarte (ex.: mitigado no caller, fora de impacto funcional, coberto por linter)

---

## Checklist de Validação

Liste apenas itens aplicáveis ao diff atual:

~~~~markdown
- [ ] Itens CRITICAL/HIGH resolvidos antes do merge
- [ ] Consumidores de contratos/interfaces verificados
- [ ] Testes adicionados ou atualizados para os bugs identificados
- [ ] Sem regressões nos módulos adjacentes
~~~~

---

## Regras de concisão

1. Nunca inclua seções vazias.
2. Agrupe achados com a mesma causa raiz sob um único item com sub-referências.
3. Referencie sempre `caminho#Llinha` (nunca cole arquivos inteiros).
4. Mantenha o Resumo Executivo curto (≤ 5 linhas de prosa) e idealmente ≤ 15 achados principais.
