# Roteiro de homologação ponta a ponta — login Google

**Estado:** preparado; execução real pendente de API Shadow publicada em ambiente isolado e configuração OAuth autorizada.

## Condições obrigatórias antes do teste

- [ ] Confirmar que a API atende exclusivamente ao ambiente Bravo Shadow e usa HTTPS.
- [ ] Aplicar migrations somente no projeto Supabase Shadow identificado para homologação, após backup/validação e aprovação operacional.
- [ ] Criar e validar o papel runtime com privilégios mínimos; não usar service_role como credencial da aplicação.
- [ ] Configurar no provedor Google somente as origens e URIs de redirecionamento efetivamente utilizadas pelo ambiente Shadow.
- [ ] Manter segredos OAuth e URLs de conexão apenas no gerenciador de variáveis do ambiente; nunca em Git, frontend, logs ou documentação.
- [ ] Confirmar que a configuração pública expõe apenas Client ID público e origem da API.
- [ ] Confirmar que produção e o banco Cobrança não aparecem em variáveis, conexões ou destinos do ambiente de teste.

## Casos de teste de autenticação

1. Conta Google válida, e-mail verificado, usuário interno ativo: deve entrar e receber o perfil e capacidades cadastrados no Bravo.
2. Conta Google não cadastrada: deve receber 403; nenhum usuário deve ser criado automaticamente.
3. Usuário interno inativo: deve receber 403.
4. Token inválido, expirado ou e-mail Google não verificado: deve receber 401.
5. Google Client ID ausente ou API sem banco Shadow: configuração deve permanecer desabilitada/indisponível.
6. Encerrar sessão: cliente API e token em memória devem ser descartados; área interna deve ser ocultada.
7. Recarregar a página: não deve restaurar token de localStorage, sessionStorage ou cookie.

## Casos de autorização

- Validar pelo menos Admin e Operador com contas de teste previamente cadastradas.
- Conferir acesso de leitura a cada módulo e ocultação de módulos sem capacidade.
- Tentar chamar diretamente endpoints sem capacidade: backend deve responder 403, mesmo que o botão seja manipulado no navegador.
- Conferir que ações negadas não alteram registros e que eventos de auditoria são persistidos quando aplicável.
- Validar request ID e ausência de token, e-mail ou payload sensível nos logs.

## Critério de aprovação

A homologação só é aprovada quando todos os casos acima forem executados no ambiente Shadow, com evidências de respostas HTTP, capacidades por perfil, auditoria e ausência de chamadas a sistemas de produção.

## Limites desta etapa

- Não importar dados reais.
- Não executar migrations no Supabase de produção.
- Não publicar/cortar tráfego de produção.
- Não criar ou rotacionar segredos automaticamente.
- Usar apenas usuários e dados sintéticos durante a homologação.
