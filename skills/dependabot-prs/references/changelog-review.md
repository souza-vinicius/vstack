# Revisão de changelog e breaking changes

Faça isto para todo PR com risco `medium` ou `high`. Em PR agrupado, revise só as dependências não `low` (o inventário já as separa).

## 1. Fontes, nesta ordem

1. Corpo do PR: `gh pr view <N> --json body -q .body`. O Dependabot inclui seções `Release notes`, `Changelog` e `Commits`, mas **trunca**. Nunca conclua "sem breaking changes" só por ele.
2. Releases do upstream (o link `Release notes` do corpo aponta o repositório):
   ```bash
   gh release list --repo <owner>/<repo> --limit 30
   gh release view <tag> --repo <owner>/<repo>
   ```
   Leia **todas** as releases entre a versão antiga (exclusive) e a nova (inclusive), não só a última.
3. Arquivo de changelog no tag novo (link `Changelog` do corpo), via `gh api repos/<owner>/<repo>/contents/CHANGELOG.md?ref=<tag> -q .content | base64 -d`.
4. Guia de migração do projeto quando for major (procure "migration", "upgrading", "breaking" nas releases e na documentação).
5. Metadados do registro, para requisitos de runtime: `npm view <pkg>@<ver> engines peerDependencies`, `curl -s https://pypi.org/pypi/<pkg>/<ver>/json | jq .info.requires_python`.

## 2. O que procurar

- APIs removidas, renomeadas ou com assinatura/default alterado.
- Mudança de versão mínima de runtime (Node, Python, JDK, Kotlin, Swift, OS).
- Peer dependencies que agora ficam fora do intervalo (plugins de ESLint, tipos, adaptadores).
- Mudança de comportamento silenciosa: formato de saída, serialização, timezone, defaults de segurança, regras novas de lint que viram erro no CI.
- Deprecações que o projeto já usa (viram breaking no próximo major).
- Em GitHub Actions: inputs removidos, runtime do Node da action, permissões exigidas.
- Avisos de segurança (CVE corrigida) que tornam a atualização urgente.

## 3. Confronte com o uso real

Para cada item relevante, procure o uso no repositório antes de decidir:

```bash
rg -n "<símbolo|import|opção>" --glob '!**/node_modules/**' --glob '!*.lock'
```

Um breaking change que o código não usa não bloqueia. Registre `arquivo:linha` como evidência quando usa.

## 4. Veredito por PR

Use exatamente um:

- **seguro**: nada que afete o projeto; CI verde basta.
- **precisa de ajuste**: há uso afetado; descreva a mudança de código necessária (ela vai no PR combinado ou em PR próprio, ver `fixing-prs.md`).
- **bloquear**: exige migração grande, decisão do dono ou conflita com requisito de runtime. Recomende ao usuário `@dependabot ignore ...` (o usuário executa; a skill não roda `ignore`).

Formato do registro:

```
#<N> <pacote> <de>→<para> — <veredito>
- <item do changelog> → <usado em arquivo:linha | não usado>
- Fonte: <link da release/changelog>
```
