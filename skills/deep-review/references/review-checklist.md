# Review Checklist (Núcleo Agnóstico de Stack)

Avalie os itens abaixo contra o diff e o contexto coletado. Reporte apenas achados com impacto real — ignore itens limpos e questões puramente estilísticas cobertas por formatadores/linters.

## 1. Clean Code e Manutenibilidade

- [ ] **Legibilidade**: nomes revelam intenção e domínio? Código lê sem decifração mental excessiva?
- [ ] **Coesão**: cada módulo, classe ou função tem responsabilidade clara?
- [ ] **Acoplamento**: dependências são explícitas e mínimas (sem estado global oculto)?
- [ ] **Complexidade**: funções com mais de 3 níveis de aninhamento ou lógica ramificada que pode ser simplificada?
- [ ] **Duplicação**: lógica não trivial duplicada que deveria ser compartilhada?
- [ ] **Funções longas**: funções > 40–50 linhas acumulando múltiplas responsabilidades?
- [ ] **Tamanho de arquivo**: o PR empurra um módulo/componente/hook além de 500 linhas ou qualquer arquivo além de 1000 linhas sem justificativa estrutural clara? (Sinalizar decomposição antes do merge, quando o custo de intervenção é menor.)
- [ ] **Parâmetros excessivos**: assinaturas com > 3–4 parâmetros posicionais sem objeto/struct de configuração?
- [ ] **Magic numbers/strings**: literais repetidos ou críticos sem constante nomeada?
- [ ] **Dead code**: código comentado, imports mortos, flags ou branches inalcançáveis?

## 2. Arquitetura e Contratos

- [ ] **Padrões do projeto**: a mudança respeita as convenções e camadas existentes no repositório?
- [ ] **Direção de dependências**: camadas respeitam os limites (ex.: apresentação → domínio → infraestrutura)?
- [ ] **Separação de responsabilidades**: regras de negócio misturadas com transporte HTTP, UI ou persistência?
- [ ] **Contratos e consumidores**: interfaces, tipos, esquemas, exports ou arquivos de config/JSON importados mudaram? Todos os consumidores (mesmo fora do diff) foram verificados e atualizados?
- [ ] **Dependências circulares**: alguma importação nova cria ciclo entre módulos?
- [ ] **Feature flags e rollout**: mudança arriscada ou migração exige flag, compatibilidade retroativa ou deploy em fases?
- [ ] **Código compartilhado**: alteração em biblioteca/utilitário comum afeta outros módulos consumidores?

## 3. Performance

- [ ] **Complexidade algorítmica**: loops aninhados, buscas lineares repetidas ou trabalho O(n²) evitável sobre coleções que crescem?
- [ ] **I/O e queries**: padrões N+1 em banco/API, consultas sem paginação/limite, ou chamadas em série que poderiam ser agrupadas/paralelizadas?
- [ ] **Alocações e memória**: cópias desnecessárias de payloads grandes, caches sem limite/evicção ou retenção de referências?
- [ ] **Bloqueio de thread/event loop**: operações síncronas pesadas (parsing grande, criptografia, I/O bloqueante) em caminho crítico?
- [ ] **Concorrência e contenção**: locks mantidos durante I/O, falta de timeout em chamadas externas ou ausência de backpressure?

## 4. Bugs Potenciais e Regressões

- [ ] **Nullability e tipos**: acesso a propriedades possivelmente nulas/ausentes, optional chaining excessivo escondendo invariante quebrada, ou casts inseguros (`any`, coerções forçadas, unwraps sem validação)?
- [ ] **Race conditions e idempotência**: operações assíncronas concorrentes sem controle de ordem, TOCTOU ou mutações não idempotentes em retries?
- [ ] **Edge cases**: coleções vazias, strings vazias, zero, negativos, `NaN`, overflow, fusos horários, DST e encoding?
- [ ] **Regressões históricas**: mudança reintroduz comportamento corrigido em commits recentes da área?
- [ ] **Tratamento de erro**: `catch`/`except` genérico silenciando falhas, promises/futures sem tratamento, ou bloco `finally` sem `catch` re-lançando exceção que callers não tratam?
- [ ] **Fix-regression**: a correção sugerida no review pode introduzir um novo bug? (Ex.: adicionar `await` em função com `finally` sem `catch` expondo exceção não tratada ao caller.)
- [ ] **Estado inconsistente**: múltiplas fontes de verdade para o mesmo dado ou transições de estado inválidas?
- [ ] **Cleanup de recursos**: arquivos, conexões, timers, listeners e subscriptions encerrados em caminhos de erro?

## 5. Segurança (Linha de Base)

*(Para auditoria AppSec/OWASP dedicada de auth, billing, webhooks ou superfícies públicas, recomenda-se uma revisão focada em segurança.)*

- [ ] **Dados sensíveis**: PII, tokens, credenciais ou chaves expostos em logs, telemetria, erros ou respostas?
- [ ] **Validação de entrada**: dados externos (HTTP, CLI, webhooks, arquivos, deep links) validados antes do uso?
- [ ] **Injeção**: concatenação de entrada não confiável em SQL, comandos de shell, templates, URLs ou caminhos de arquivo (path traversal)?
- [ ] **Autorização e autenticação**: novos endpoints/ações checam permissão e escopo de tenant/usuário?
- [ ] **Dependências**: novas dependências ou bumps minor/major sem revisão de changelog/breaking changes ou com alertas conhecidos?

## 6. Testabilidade

- [ ] **Cobertura comportamental**: regras de negócio novas ou alteradas possuem testes verificando comportamento (não apenas implementação)?
- [ ] **Cenários negativos**: caminhos de erro, limites e condições de contorno estão cobertos?
- [ ] **Isolamento e determinismo**: testes livres de dependência de relógio real, ordem de execução, rede externa ou estado global compartilhado?
- [ ] **Honestidade dos testes**: nome e asserções do teste realmente provam o que afirmam (ex.: não chamar teste sequencial de "concorrente", não atualizar snapshots cegamente)?
