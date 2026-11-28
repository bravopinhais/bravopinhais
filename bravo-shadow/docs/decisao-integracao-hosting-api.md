# Decisão técnica pendente — hospedagem da API Bravo Shadow

**Status:** bloqueado por decisão de arquitetura; nenhuma publicação ou alteração de infraestrutura autorizada.

## Estado verificado no código

- O frontend Shadow é estático e contém o cliente HTTP comum em `frontend/js/bravo-api.js`.
- O bootstrap exige configuração explícita e valida que `apiBase` tenha a mesma origem da página (`window.location.origin`).
- A configuração pública `/api/v1/auth/config.js` é servida pela própria aplicação FastAPI.
- A API FastAPI serve o diretório `frontend/` na mesma origem quando executada no backend.
- A API utiliza `BRAVO_DATABASE_URL` exclusivamente no servidor para abrir conexões PostgreSQL; a URL não deve ser enviada ao navegador.
- A autenticação Google envia o ID token ao endpoint `/api/v1/auth/me`, que valida a identidade e resolve o perfil interno Bravo.

## Consequência para GitHub Pages e Supabase

GitHub Pages hospeda somente arquivos estáticos; não executa FastAPI nem disponibiliza as rotas `/api/v1/*`. Portanto, publicar o frontend isoladamente no GitHub Pages não satisfaz a arquitetura same-origin atual.

O projeto Supabase escolhido fornece PostgreSQL, mas não hospeda automaticamente este backend Python FastAPI. O banco e a API são componentes distintos.

Assim, a combinação GitHub Pages + Supabase, sem um backend HTTPS adicional, não completa a aplicação funcional. Não se deve contornar isso expondo credenciais PostgreSQL, usando `service_role` no navegador ou apontando o frontend para uma API não validada.

## Caminhos tecnicamente possíveis

1. Hospedar FastAPI e frontend juntos em um serviço HTTPS compatível com Python, mantendo a origem única já exigida pelo código.
2. Manter frontend no GitHub Pages e hospedar FastAPI em outro domínio HTTPS; nesse caso será necessária uma alteração explícita e revisada no contrato de configuração, CORS por allowlist, política de origem e testes de segurança cross-origin.

## Restrições até decisão

- Não escolher nem provisionar hospedagem por conta própria.
- Não publicar ou alterar GitHub Pages/produção.
- Não habilitar CORS curinga.
- Não alterar o bootstrap para aceitar qualquer domínio.
- Não conectar a API ao Supabase até que a função de runtime, roles, grants, RLS e migrations cloud-safe estejam revisados.
- Não importar dados reais.

## Próximo critério de desbloqueio

Definir onde a API FastAPI ficará hospedada, com HTTPS e segredos exclusivamente no servidor. Após essa decisão, adaptar a configuração e executar homologação integrada de login Google, resolução de usuário ativo, autorização por capacidade e persistência PostgreSQL usando apenas dados sintéticos.
