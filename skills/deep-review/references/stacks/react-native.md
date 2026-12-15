# Stack Overlay: React Native / Expo / TypeScript Mobile

Carregue este complemento junto com [../review-checklist.md](../review-checklist.md) somente quando o repositório analisado usar React Native, Expo ou TypeScript mobile.

## 1. Performance (React Native / React)

- [ ] **Re-renders desnecessários**: componentes pesados re-renderizam sem mudança relevante de props ou estado?
- [ ] **Memoização**: `useMemo`, `useCallback` e `React.memo` ausentes onde há impacto medido, ou aplicados em excesso sem benefício real?
- [ ] **Listas longas**: `FlatList` / `SectionList` / `FlashList` com `keyExtractor` estável (sem índice mutável), `renderItem` estável e props de virtualização adequadas (`windowSize`, `getItemLayout` quando tamanho fixo)?
- [ ] **Alocações e closures no render**: objetos, estilos ou funções inline criados no render e passados a filhos memoizados?
- [ ] **Hooks e `useEffect`**: array de dependências correto, função de cleanup presente (listeners, timers, subscriptions, `AbortController`) e ausência de loops infinitos?
- [ ] **State stale**: closures capturando valor antigo de estado em callbacks assíncronos; uso de updater funcional `setState(prev => ...)` quando necessário?
- [ ] **Thread JS e Bridge/JSI**: parsing pesado, loops longos ou chamadas nativas em excesso bloqueando a thread JS ou a animação?
- [ ] **Imagens e bundle**: dimensões explícitas, estratégia de cache/lazy loading e imports com tree-shaking (evitar puxar bibliotecas inteiras)?

## 2. Mobile, Plataforma e UX

- [ ] **Diferenças iOS / Android**: comportamentos específicos (`Platform.OS`, sombras, elevação, permissões, back button do Android) tratados?
- [ ] **Safe areas e teclado**: respeito a notch/home indicator (`SafeAreaView` / `useSafeAreaInsets`) e proteção contra sobreposição do teclado (`KeyboardAvoidingView` / scroll)?
- [ ] **Navegação e deep links**: transições podem deixar a pilha de navegação em estado inconsistente? Deep links validam parâmetros antes de navegar?
- [ ] **Acessibilidade**: `accessibilityLabel`, `accessibilityRole` e foco/contraste preservados em elementos interativos?
- [ ] **Offline e reconexão**: fluxos de rede tratam queda de conexão, timeout e retry sem corromper estado local?
- [ ] **Compatibilidade com Hermes**: uso de APIs JS/Intl/regex compatíveis com o runtime Hermes alvo do projeto?

## 3. Segurança Mobile

- [ ] **Armazenamento local**: tokens, sessões ou dados sensíveis gravados em `AsyncStorage` sem criptografia em vez de Keychain / Keystore / SecureStore?
- [ ] **Permissões de dispositivo**: câmera, localização, notificações ou arquivos pedidos apenas no momento de uso com tratamento de recusa?
- [ ] **Deep link injection**: URLs e parâmetros vindos de intents/universal links validados contra redirecionamento aberto ou ações privilegiadas?
