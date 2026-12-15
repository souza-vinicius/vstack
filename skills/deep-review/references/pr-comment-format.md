# PR Comment Format (`--post`)

Templates para publicação de revisões via GitHub Pull Request Reviews API (Estágio 4).

## Review Body (resumo no topo do review)

Enviado no campo `body` do payload da API:

~~~~markdown
## Deep Review — [RISCO GERAL]

| Dimensão | Valor |
| --- | --- |
| **Risco geral** | `[RISCO GERAL]` |
| **Arquivos no diff** | N |
| **Arquivos de contexto analisados** | M |
| **Problemas encontrados** | X critical, Y high, Z medium, W low |

**Arquivos adicionados ao contexto:**
- `path/to/file.ext` — motivo

<Parágrafo de 2–3 frases: resumo da mudança, principal risco e recomendação geral.>
~~~~

## Inline Comment Templates

### `CRITICAL` / `HIGH` — com `suggestion`

Use bloco `suggestion` **somente** quando o código proposto for **textualmente diferente** das linhas marcadas no diff. Se não houver substituição direta diferente do original, use o formato sem `suggestion`.

~~~~markdown
**[CRITICAL]** Título curto do problema.

**Impacto:** O que acontece em produção se não for corrigido.

**Recomendação:** Por que a alteração abaixo resolve o problema.

```suggestion
// código corrigido que substitui exatamente as linhas marcadas
```
~~~~

### `CRITICAL` / `HIGH` — sem `suggestion`

Use quando a correção envolve múltiplos trechos ou decisão de design:

~~~~markdown
**[HIGH]** Título curto do problema.

**Impacto:** O que acontece em produção se não for corrigido.

**Recomendação:** Passos concretos para resolver.

```<lang>
// exemplo ilustrativo (não aplicável como suggestion direta)
```
~~~~

### `MEDIUM`

~~~~markdown
**[MEDIUM]** Título curto do problema.

**Impacto:** Por que importa.
**Recomendação:** Como resolver.
~~~~

### `LOW` / `SUGGESTION`

~~~~markdown
**[LOW]** Descrição em 1 frase. → Recomendação em 1 frase.
~~~~

## Issues fora do diff

Achados em arquivos de contexto não presentes no diff (ou em linhas não retornadas por `scripts/diff_line_resolver.py`) **nunca** vão em `comments[]` (causam HTTP 422). Inclua-os no `body` do review:

~~~~markdown
## Observações em arquivos relacionados

### [MEDIUM] Título — `path/to/file.ext`
Descrição do problema e recomendação.
~~~~

## Regras para o payload JSON

1. Mantenha comentários inline concisos; o detalhamento completo fica no chat.
2. Só poste comentários inline em linhas confirmadas por `scripts/diff_line_resolver.py`.
3. Para `suggestion` multi-linha, informe `start_line`, `line`, `start_side: "RIGHT"` e `side: "RIGHT"`.
4. Agrupe `LOW`/`SUGGESTION` do mesmo arquivo quando compartilharem contexto.
5. Grave sempre o payload em arquivo temporário privado e exclusivo e passe via `--input`; nunca use heredoc de shell (`<<EOF`).
