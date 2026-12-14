# Inicialização, background e prevenção

## Fontes de evidência
Examinar:
- `~/Library/LaunchAgents`, `/Library/LaunchAgents`, `/Library/LaunchDaemons`.
- `sfltool dumpbtm`, preservando o UID/domínio de cada seção.
- `launchctl print-disabled gui/UID` e `launchctl print-disabled system`.
- `launchctl print DOMÍNIO/LABEL`, exibindo somente estado, caminho, programa, PID, execuções e última saída.
- Itens de login via System Events quando permitido.
- Plists embutidos em apps apontados pelo cadastro BTM, especialmente `Contents/Library/LaunchAgents`.

Não imprimir `ProgramArguments`, `EnvironmentVariables`, logs, URLs com tokens ou plists completos. Para identificar um executável, usar `Program`, `BundleProgram` ou apenas o primeiro elemento de `ProgramArguments`. Não executar o conteúdo de plists.

Consultar preferências específicas só se a chave for conhecida e relevante. Chave ausente não significa opção desativada: pode haver valor padrão ou outro mecanismo. `TALLogoutSavesState=1` sinaliza salvamento de estado; não prova sozinho quais apps serão reabertos.

## Interpretar corretamente
- `RunAtLoad=true`: iniciar quando o job é carregado; não necessariamente permanecer ativo.
- `KeepAlive=true`: manter/reiniciar o processo. Dicionários são condicionais; `SuccessfulExit=false` não equivale a reinício após toda saída.
- `StartInterval`/`StartCalendarInterval`: tarefas periódicas, possivelmente sem consumo entre execuções.
- `MachServices`/`Sockets`: ativação sob demanda; serviço carregado sem PID não significa falha.
- `Disabled` no arquivo pode ser sobreposto. Em `print-disabled`, `=> disabled` é diferente de `=> enabled`; preservar texto bruto do override.
- BTM `enabled, disallowed`: registro habilitado, mas não autorizado pela política de background. Confirmar processo/serviço atual antes de afirmar que não roda.
- BTM é registro de configuração e pode conter resíduos. Override desativado pode impedir um registro BTM permitido. Processo iniciado manualmente pode existir apesar de autostart bloqueado.
- Grupos de desenvolvedor e extensões não são equivalentes a apps residentes.
- Um caminho ausente pode indicar desinstalação, link quebrado ou atualização de versão. Corrigir pelo instalador/gerenciador apropriado; não excluir automaticamente.
- Uma única saída 78/EX_CONFIG não comprova loop de reinício. Comparar contador `runs` ao longo do tempo antes de alegar tentativas contínuas.

## Priorização
Classificar cada candidato:
1. **Sob demanda:** backend, agente de AI, banco ou watcher com consumo medido e sem necessidade contínua confirmada.
2. **Manter:** launcher usado diariamente, driver de periférico necessário, sincronização desejada, atualização de segurança.
3. **Corrigir:** executável ausente, erro de configuração ou versão antiga fixada no caminho.
4. **Já inativo:** registro bloqueado/desativado e nenhum processo correspondente; não prometer economia.
5. **Investigar:** origem de abertura desconhecida ou política contraditória; declarar a lacuna.

Não presumir que o usuário possa parar agentes que atendem mensagens, bancos usados por projetos, sincronizadores ou serviços de acesso remoto. Relatar opções com as dependências. Não desativar atualizações para economizar pouca memória ociosa.

## Limpeza e mudanças autorizadas
Explicar antes de executar:
- `purge`: limpa cache de disco em RAM; não apaga modelos nem libera alocações anônimas. É diagnóstico de cache frio, com possível lentidão temporária. Não agendar.
- Encerrar apps normalmente libera suas alocações, mas cache de arquivos pode permanecer.
- Desativar autostart não garante parar um processo já ativo; encerrar o processo não garante impedir nova inicialização.
- “Fechar janela/aba” pode manter app ou servidor ativo.
- Não recomendar apagar caches no SSD, desativar swap/compressão ou matar processos de sistema como limpeza de RAM.

Para alterações solicitadas, revalidar serviço, explicar impacto, registrar configuração anterior e reversão. Preferir interface/gerenciador do aplicativo; para serviços Homebrew confirmar instalação e nome antes de usar o gerenciador. Não apagar plists como primeiro passo. Medir antes/depois e reconhecer que cache e carga variam.

## Formato do inventário
Apresentar componente, origem de inicialização, política, estado efetivo, consumo atual, dependências e recomendação. Destacar mudanças desde a última amostra. Distinguir ganho de RAM de mera remoção de resíduos.
