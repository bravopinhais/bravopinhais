# Auditoria das rotas de escrita da API — 28/11/2026

Escopo: inspeção estática dos routers FastAPI da branch `bravo-shadow`. Foi verificado se cada rota de mutação aplica dependência de capacidade e encaminha principal autenticado e `request.state.request_id` ao serviço. Isto não substitui teste HTTP de ponta a ponta.

## Resultado por módulo

| Módulo | Rotas de escrita observadas | Principal/capacidade | request_id | Resultado estático |
|---|---|---|---|---|
| Financeiro | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Plano de Contas | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Formas Monetárias | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Estoque | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Acertos de Estoque | POST | Sim | Encaminhado | Conforme com ressalva: serviço não rejeita request_id ausente antes de construir evento |
| Categorias | POST, DELETE | Sim | Encaminhado | Conforme |
| Motivos de Acerto | POST, DELETE | Sim | Encaminhado | Conforme |
| Documentos | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Moradores | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Moradores — importação | POST /importar | Sim | Encaminhado | Rota existe, mas o serviço falha fechado com sink persistente; manter indisponível no Shadow até contrato de lote auditado |
| Fornecedores | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Empregados | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Contas Bancárias | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Condomínio | PUT | Sim | Encaminhado | Conforme |
| Conselheiros | POST, PUT, DELETE | Sim | Encaminhado | Conforme |
| Usuários | POST, PUT, desativar | Sim | Encaminhado | Conforme: usa métodos cadastrais e desativação auditada |
| Usuários — exclusão | DELETE | Sim | Não aplicável | Retorna HTTP 410; exclusão física explicitamente proibida |
| Configurações | PATCH individual, POST em massa | Sim | Encaminhado | Conforme |

## Pontos que exigem atenção

1. **Acertos de estoque:** a rota encaminha o request_id, mas `AcertosEstoqueService.create` não exige que ele seja uma string não vazia antes de criar o `AuditEvent`. O sink deve continuar recebendo o valor do middleware, mas recomenda-se endurecer o serviço e testar ausência de identificador.
2. **Importação de moradores:** endpoint permanece no código; com PostgreSQL e auditoria ativa, o serviço retorna 503 antes de gravar. A capacidade `moradores:import` não deve ser concedida no Shadow enquanto a operação em lote não tiver transação e evento(s) auditados próprios.
3. **Usuários:** a rota POST/PUT chama `create_cadastral` / `update_cadastral`; DELETE não apaga e retorna 410; desativação usa método dedicado. Não redirecionar essas rotas aos métodos genéricos `create` / `update`.
4. **Cobertura de integração:** inspeção do router confirma encadeamento de argumentos, não prova que cada rota conclui commit + auditoria juntos, que cada capability está corretamente atribuída, nem que falhas SQL retornam o status esperado. Isso exige testes HTTP com PostgreSQL descartável.
5. **request_id:** vários routers leem `request.state.request_id` via `getattr`. Confirmar em teste de aplicação que o middleware sempre cria um identificador para todas as requisições, incluindo caminhos de erro.

## Próxima sequência segura

- Endurecer `AcertosEstoqueService.create` para exigir request_id não vazio quando o sink persistente estiver ativo.
- Criar testes HTTP/PostgreSQL para provar, por módulo, que sucesso grava o evento na mesma transação e falha no audit sink reverte a mutação.
- Testar que importação em lote de moradores falha sem alterar registros.
- Testar que DELETE de usuários retorna 410 e que a desativação gera auditoria.
- Não remover wrappers de escrita pendente, não aplicar grants hospedados e não publicar.

**Status:** revisão estática registrada. Nenhuma rota foi habilitada, nenhum banco ou deployment foi alterado.
