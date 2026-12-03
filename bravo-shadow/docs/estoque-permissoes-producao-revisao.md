# Revisão de acesso ao estoque em produção

Não executar automaticamente. A conexão efetiva de produção ainda deve ser confirmada.
Projeto inspecionado: Bravo Shadow. As colunas fornecedor, origem e senha_cadeado já existem.

## Requisitos
- Confirmar identidade da conexão de produção sem divulgar a URL ou segredo.
- Preservar RLS e o acesso exclusivamente por backend autenticado.
- Verificar privilégios de coluna e de tabela para a role efetiva, incluindo acertos_estoque.
- A leitura de estoque precisa incluir fornecedor, origem e senha_cadeado somente na API autorizada.
- Cadastro e edição exigem INSERT e UPDATE específicos e políticas RLS correspondentes; não conceder acesso a anon, authenticated ou PUBLIC.
- A edição usa SELECT FOR UPDATE e consulta de histórico; preservar a proteção de saldo.
- A auditoria precisa permitir INSERT dos eventos estoque:create, estoque:update, estoque:quantity_update e estoque:delete, com entidade estoque, identificador e ator válidos. Não conceder edição/exclusão da auditoria.
- Não habilitar DELETE nesta etapa sem revisar a política de exclusão e referências.
- Não reutilizar a role de importação para a aplicação.

## Validação
Reproduzir a role real em ambiente descartável, verificar operações autorizadas e negativas, rollback de auditoria, duplicidade concorrente e preservação de registros antigos. Verificar também que senha do cadeado não é incluída em exportações.
Somente após essa validação, aplicar a mudança específica de produção e publicar a versão consolidada.
