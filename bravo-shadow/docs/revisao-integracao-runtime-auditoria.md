# Revisão da integração entre runtime, autorização e auditoria

**Data:** 28/11/2026  
**Escopo:** revisão estática do composition root, autenticação Google, autorização HTTP, adapters PostgreSQL e sink de auditoria.  
**Ambiente:** branch `bravo-shadow`; nenhuma conexão com banco hospedado.

## 1. Resultado da inspeção do código

### Fronteira de conexão

- `build_storage_services` recebe uma única `connection_factory` no modo PostgreSQL.
- A mesma fábrica é entregue aos repositórios de domínio, ao `PostgresUsuariosRepository`, ao `PostgresModuleSettingsRepository` e ao `PostgresAuditSink`.
- Essa composição mantém as operações de negócio e seus eventos de auditoria na mesma conexão/transação quando os adapters chamam `append_in_transaction`.
- A fábrica de preparação `BRAVO_MIGRATION_DATABASE_URL` é separada e não é usada no startup da API.
- Não foi identificada leitura/escrita do ledger de revisão ou da tabela `google_identities` pela composição runtime examinada.

**Decisão técnica desta etapa:** manter uma única role técnica de runtime é coerente com a composição atual e com a atomicidade existente. Separar a credencial do sink exigiria redesenhar transações; não deve ser feito apenas por separação nominal de classes.

### Auditoria transacional

- `PostgresAuditSink.append_in_transaction` usa a conexão recebida, não executa commit/rollback e não fecha a conexão do chamador.
- `PostgresAuditSink.append` abre sua própria unidade de trabalho para eventos independentes, como auditoria de falha HTTP.
- `PostgresModuleSettingsRepository` executa lock, upsert e evento de auditoria na mesma unidade de trabalho.
- `PostgresUsuariosRepository` contém operações administrativas auditadas na mesma transação.
- Os testes existentes cobrem falha de auditoria com rollback em configurações, usuários e movimentos de estoque, além de concorrência em operações críticas.

### Autenticação e autorização HTTP

- O token Google é validado no servidor; o e-mail precisa estar verificado.
- O vínculo interno exige exatamente um cadastro Bravo correspondente e status `Ativo`.
- O perfil/capacidades vêm do cadastro interno, não de claims de perfil enviados pelo navegador.
- A inspeção dos 19 routers de negócio encontrou dependência de identidade Google e barreira de capacidade nas rotas de negócio. A exceção funcional é `/api/v1/auth/me`, que apenas retorna a identidade já validada; `/api/v1/auth/config.js` e health/configuração pública não concedem acesso a dados.
- O teste automatizado `test_route_authentication_coverage.py` verifica a cobertura de identidade e capacidade na árvore de rotas.

## 2. Limite importante do RLS proposto

As policies `bravo_shadow_runtime_access` usam `FOR ALL ... USING (true) WITH CHECK (true)` para a role técnica. Isso significa:

- RLS separa a role runtime de `PUBLIC`, `anon`, `authenticated` e das tabelas internas sem grants;
- RLS **não** separa Admin de Operador nem aplica autorização por usuário/linha;
- o banco vê a identidade técnica do serviço, não o principal Google individual;
- a autorização individual depende integralmente de cada rota de negócio passar pelas dependências de autenticação e capacidade do backend.

Portanto, a role runtime deve existir somente como credencial privada do backend, nunca no navegador. Qualquer vazamento dessa credencial permitiria exercer os grants técnicos sem passar pela matriz de capacidades HTTP. A revisão de rotas é uma condição de segurança, mas não transforma essas policies em isolamento por usuário.

## 3. Ampliação da homologação PostgreSQL descartável

O script `scripts/homologar-roles-runtime-postgres.py` foi ampliado para:

- verificar a matriz completa de privilégios das 17 tabelas operacionais/auditoria, incluindo privilégios proibidos;
- abrir sessão LOGIN independente, confirmar `session_user`, `current_user` e membership herdada sem permissão de `SET ROLE`;
- comprovar o lock e a gravação de configuração com evento de auditoria;
- comprovar rollback conjunto: configuração e evento não permanecem se a transação for revertida;
- continuar negando leitura/alteração de auditoria, truncamento de histórico e acesso a identidade Google e tabelas de preparação/importação.

O workflow aplica a proposta SQL apenas no serviço PostgreSQL efêmero do CI, depois da inspeção somente leitura das migrations.

## 4. Bloqueios e conclusão

- Nenhuma migration, role, membership, grant ou policy foi aplicada ao Supabase hospedado.
- Nenhuma credencial foi configurada no Render.
- Nenhum dado real foi importado.
- A role de runtime ainda é uma proposta homologada em CI, não uma configuração aprovada para ambiente hospedado.
- Os módulos cujos adapters permanecem protegidos por `_WritesPendingAuditRepository` continuam com mutações bloqueadas; permissões SQL não os ativam.
- O aceite final ainda depende de revisão humana do escopo dos grants, da política de segredo da credencial runtime, do ambiente Render e da autorização explícita para qualquer alteração remota.

**Conclusão:** a arquitetura atual mantém coerência entre a conexão compartilhada e a auditoria transacional. O RLS proposto é uma barreira por role técnica, não uma segunda camada de autorização individual. A autenticação Google e a matriz de capacidades HTTP continuam sendo indispensáveis. Esta revisão não autoriza conexão hospedada nem importação.
