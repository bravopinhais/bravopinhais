# Matriz de auditoria transacional por módulo — 28/11/2026

Escopo: revisão estática da branch `bravo-shadow`. Esta matriz não substitui testes de integração por rota nem autoriza habilitar gravações em hospedagem.

## Classificação

| Módulo | Caminho de escrita observado | Situação no backend PostgreSQL | Decisão |
|---|---|---|---|
| Financeiro | create, update com versão, delete | Métodos auditados no repositório e evento na mesma transação; serviço exige ator quando sink está ativo | Integrado; manter homologação por rota |
| Plano de Contas | create, update com versão, delete | Métodos auditados e mesma transação | Integrado; manter homologação por rota |
| Formas Monetárias | create, update, delete | Métodos auditados e mesma transação | Integrado; manter homologação por rota |
| Estoque | create, update, quantidade, delete | Métodos auditados; serviço exige identidade e sink | Integrado no serviço; wrapper de storage ainda bloqueia CRUD genérico, portanto validar endpoints específicos |
| Acertos de Estoque | movimentação | Operação dedicada saldo + histórico + auditoria atômicos; wrapper bloqueia mutações genéricas | Integrado para movimentação dedicada; importação/exclusão genérica não liberar |
| Categorias | create, delete | Métodos auditados; wrapper bloqueia mutações genéricas | Integrado no serviço, mas validar endpoints específicos e cobertura de update (não há update no serviço examinado) |
| Motivos de Acerto | create, delete | Métodos auditados; wrapper bloqueia mutações genéricas | Integrado no serviço, mas validar endpoints específicos e cobertura de update |
| Documentos | create, update, delete | Métodos auditados; wrapper bloqueia mutações genéricas | Integrado no serviço; validar rotas e vínculos |
| Moradores | create, update, delete | Métodos auditados; importação em lote explicitamente bloqueada com sink | Integrado no serviço; lote continua bloqueado |
| Fornecedores | create, update, delete | Métodos auditados; exige ator ativo quando sink está configurado | Integrado no serviço; validar rotas |
| Empregados | create, update, delete | Métodos auditados; exige ator ativo quando sink está configurado | Integrado no serviço; validar rotas |
| Contas Bancárias | create, update, delete | Métodos auditados | Integrado no serviço; validar rotas |
| Condomínio | update | Método auditado; exige ator ativo e request_id | Integrado apenas para atualização; storage wrapper bloqueia mutações genéricas |
| Conselheiros | create, update, delete | Métodos auditados; exige ator e request_id | Integrado no serviço; storage wrapper bloqueia mutações genéricas |
| Usuários | create_cadastral, update_cadastral, deactivate | Métodos dedicados auditados no repositório; exclusão física proibida | Fluxos dedicados auditáveis; revisar rotas administrativas e impedir uso dos métodos genéricos create/update sem auditoria |
| Configurações | set_module, set_modules | Repositório usa set_states_audited; exige sink e eventos | Integrado; testar LOCK TABLE + UPSERT + auditoria na mesma transação |

## Bloqueios e riscos remanescentes

1. `UsuariosService.create()` e `update()` são métodos genéricos sem auditoria. Não devem ser expostos por rotas PostgreSQL; as rotas devem usar exclusivamente `create_cadastral`, `update_cadastral` e `deactivate` com principal autenticado.
2. A matriz de métodos não prova que todas as rotas passam `actor` e `request_id`. É necessária conferência endpoint a endpoint, inclusive dependências de autorização.
3. `MoradoresService.import_batch()` falha fechado quando o sink PostgreSQL está ativo; manter bloqueado até desenho próprio de lote atômico e auditado.
4. Os wrappers `_WritesPendingAuditRepository` continuam bloqueando mutações genéricas de estoque, acertos, categorias, motivos, documentos, condomínio e conselheiros. Não remover esses bloqueios com base apenas na existência de métodos auditados.
5. A proposta de permissões SQL continua sem aplicação no Supabase hospedado. O Render continua sem credenciais de banco.
6. A homologação PostgreSQL cobre rollback de estoque e auditoria, concorrência de movimentos e algumas rotas; ainda precisa cobrir sistematicamente todos os módulos, falhas de auditoria, autorização por perfil e request_id.

## Próxima sequência segura

- Auditar o roteamento FastAPI e provar que cada endpoint de escrita chama o método auditado correto com principal e request_id.
- Adicionar testes de integração de rollback por módulo, começando por Financeiro, Plano de Contas, Formas Monetárias e Configurações.
- Preservar bloqueios onde não houver teste de integração e rota validada.
- Só então reavaliar permissões hospedadas, mediante autorização explícita.

**Status:** análise estática registrada; não foram alterados serviços, permissões, bancos, credenciais ou deployments.
