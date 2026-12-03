# SGCondo — roteiro de homologação antes da publicação

## Bloqueios
- GitHub Actions 1258: quatro grupos aprovados; não prova as permissões do banco hospedado.
- Perfil restrito consultado no Supabase: leitura incompleta e sem gravação em estoque, financeiro e moradores. Identidade efetiva da conexão Vercel ainda não confirmada.
- Vercel retornou 402 por limite diário. Não promover prévias incompatíveis nem contornar a quota com outras contas.

## Ordem de homologação (somente PostgreSQL descartável)
1. Aplicar o schema-base e as migrações versionadas. Conferir RLS, grants existentes, constraints e papéis.
2. Reproduzir o perfil hospedado com role de teste NOLOGIN/NOBYPASSRLS e grants mínimos existentes.
3. Validar os quatro campos financeiros opcionais de `sql-financeiro-metadados-revisao.sql`. Não inventar datas, valores ou situações para registros antigos.
4. Validar `sql-estoque-permissoes-hosted-revisao.sql`, `sql-moradores-permissoes-hosted-revisao.sql` e `sql-financeiro-permissoes-hosted-revisao.sql`. Todos têm ROLLBACK intencional. Somente no banco descartável, converter a última instrução em COMMIT para executar testes com a role restrita.
5. Verificar leitura dos novos campos, inclusão, edição, versionamento financeiro e rollback de alterações quando a auditoria falhar. Verificar que anon/authenticated não recebem novos acessos, que a role não altera auditoria e que DELETE/TRUNCATE continuam bloqueados.
6. Testar importação de moradores com duplicidades, conflito concorrente, lock e rollback integral; não conceder privilégios amplos somente para permitir LOCK. Manter importação e exclusão física desativadas até validação específica.
7. Adequar interface financeira ao cancelamento com histórico; manter exclusão física bloqueada.
8. Conferir módulos dependentes (dashboard, acertos, categorias, contas) separadamente. Não inferir que os três roteiros habilitam todas as gravações.

## Documentos — próxima frente de melhorias
- Revisar schemas, serviço, armazenamento, API e interface legada antes de alterar.
- Preservar documentos existentes e manter acesso exclusivamente autenticado e autorizado.
- Listar metadados sem baixar o conteúdo; carregar arquivo individual apenas sob demanda.
- Auditar acessos sem registrar títulos, nomes de arquivo ou conteúdo; validar tamanho e tipo, controlar download e impedir links públicos permanentes.
- Testar acesso negado, isolamento dos arquivos, cadastro/edição conforme permissões e preservação em falhas. Não habilitar exclusão física sem avaliação de retenção.

## Produção
Confirmar identidade da conexão efetiva no diagnóstico Master e comparar privilégios com os resultados de homologação. Conferir backup recuperável, inventário agregado antes/depois e plano de reversão. Aplicar apenas scripts especificamente revisados para o schema hospedado; não aplicar cegamente o histórico local. Executar testes de navegador e publicar um pacote consolidado somente após liberação da quota, aprovação dos testes e compatibilidade do banco. Não incluir credenciais ou dados pessoais nas evidências.
