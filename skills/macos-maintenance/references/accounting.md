# Contabilidade de RAM e investigação aprofundada

## Unidades e identidades
Usar GiB = bytes / 2^30 e MiB = bytes / 2^20. Ler o tamanho da página no cabeçalho de `vm_stat`; não fixar 16 KiB, pois Intel e outros ambientes podem diferir.

Em amostras de macOS nas quais as identidades se verificam:
- `active + inactive + speculative = anonymous + file-backed`.
- Aproximação de `top used = active + inactive + wired + compressor físico`.
- `top unused ≈ free + speculative`.
- `file-backed dentro de top used ≈ file-backed - speculative`.
- `resíduo = RAM instalada - (active + inactive + speculative + free + wired + compressor físico)`.

Não chamar automaticamente o resíduo de vazamento ou reserva de hardware. Comparar com `boot_carveout` via `footprint --sysFootprint`; manter explícita qualquer diferença restante.

Tratar `purgeable` como subconjunto, não parcela adicional. `page_reusable_count` é um contador global obtido em outra consulta: usar apenas como subcategoria aproximada da memória anônima quando compatível com os contadores/versão. Não forçar a subtração se negativo ou inconsistente. O coletor deixa essa decomposição separada da soma principal.

## Três medições diferentes
- `top MEM`/physical footprint: cobrança de memória ao processo, não todo seu conjunto de páginas residentes. Pode excluir páginas limpas/reutilizáveis e incluir cobrança por memória comprimida.
- RSS: páginas residentes vistas pelo processo; páginas compartilhadas podem ser duplicadas entre processos.
- Contadores globais: usados para reconciliar RAM física sem somar as mesmas páginas várias vezes.

No `vmmap`, “swapped” pode incluir memória comprimida mesmo quando o swap em disco é zero. `Pages stored in compressor` é o tamanho lógico original; `Pages occupied by compressor` é a RAM realmente ocupada pelo compressor. Não somar os dois.

`footprint Reclaimable` não é sinônimo perfeito de `vm.page_reusable_count`. Evitar somar categorias de processos como se fossem uma partição exata da memória física. Apresentar a atribuição por app como estimativa e a reconciliação global separadamente.

## Escalonamento seletivo
Identificar executável, pai e diretório de trabalho com `ps -axo pid=,ppid=,comm=` e `lsof -a -p PID -d cwd,txt -Fn`. Não usar `ps aux`/`ps eww` indiscriminadamente: argumentos e ambiente podem conter credenciais.

Usar `footprint` para confirmar:
- `phys_footprint` e pico.
- Categorias recuperáveis, bibliotecas limpas e páginas gráficas.
- Dados globais `boot_carveout`, `sys_wired`, `sys_unwired`, `sys_footprint`.

Tratar `sys_footprint` como outra definição de uso, não sinônimo exato de `top used` ou Monitor de Atividade. Não inferir fórmulas não verificadas.

Consultar `ioreg -r -c IOAccelerator -l -w 0` e filtrar apenas contadores numéricos de memória de `PerformanceStatistics`. Distinguir “Alloc system memory” de “In use system memory”. Não presumir que a diferença represente RAM física exclusiva ou que cubra toda a GPU. Consultar `zprint -l` se wired crescer, respeitando campos indisponíveis/zerados sem privilégios.

## Residência de arquivos
Selecionar candidatos com `lsof` ou caminhos de caches conhecidos, não pelo tamanho isoladamente. Usar `file_residency.rb`:
- Aceitar arquivos regulares explícitos e acessíveis.
- Deduplicar por dispositivo/inode; reconhecer que clones APFS ainda podem compartilhar páginas.
- Usar `mmap(PROT_READ, MAP_SHARED)`, `mincore`, `munmap`.
- Não ler/tocar páginas, nem executar `madvise`, `mlock` ou expulsão de cache.
- Não prometer uma medição atômica: os arquivos podem mudar ou suas páginas sair da RAM durante a consulta.

O mapeamento adiciona pequenos custos de metadados; não é impacto literalmente zero. O resultado mede residência, não qual processo causou o cache nem se o arquivo está sendo usado para inferência.

## Lições do caso que originou a skill
Usar como hipóteses, nunca como fatos atuais:
- Um download de modelo terminou e o processo encolheu, mas páginas dos arquivos continuaram no cache.
- Aplicativos baseados em Electron/WebKit mantinham reservas recuperáveis não evidentes no footprint principal.
- Serviços de AI/backend continuavam ativos sem janelas; o nome Python sozinho não identificava a aplicação.
- O total “used” do `top` incluía páginas de arquivos e não podia ser comparado diretamente à soma de memória dos apps.
- O estado mudou durante a conversa; serviços antes ativos já estavam parados na auditoria seguinte.
- Pressão normal e swap zero eram evidências de folga naquele momento, não prova de ausência de vazamento em qualquer circunstância.
