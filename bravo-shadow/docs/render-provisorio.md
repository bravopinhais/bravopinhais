# Render provisório — Bravo Shadow

## Decisão

O Render foi escolhido como hospedagem provisória do Bravo Shadow enquanto a disponibilidade do ambiente Vercel é reavaliada. O serviço deve ser criado exclusivamente a partir da branch `bravo-shadow`.

## Configuração preparada

O arquivo `/render.yaml` na raiz do repositório é o Blueprint para o Render:
- um único Web Service com Docker;
- frontend e FastAPI no mesmo domínio;
- plano Free;
- região Ohio;
- deploy automático desativado;
- health check em `/api/v1/health`;
- sem banco PostgreSQL gerenciado pelo Render;
- URL PostgreSQL Supabase informada somente como segredo no painel do Render;
- Client ID Google público; nenhum segredo Google armazenado no repositório;
- CORS fechado por padrão.

## Bloqueios antes de conectar o banco e liberar login

O projeto Supabase Shadow selecionado ainda não contém as tabelas do Bravo e não possui migrations cloud-safe registradas. As migrations existentes foram preparadas para homologação descartável e não podem ser aplicadas diretamente ao projeto cloud sem revisão.

Antes de configurar `BRAVO_DATABASE_URL` e considerar o login operacional, são necessários:
1. migration cloud-safe revisada;
2. roles, grants e RLS definidos e revisados;
3. validação do Google ID token e vínculo com exatamente um usuário interno ativo;
4. testes integrados contra PostgreSQL isolado;
5. autorização explícita para aplicar o schema no projeto Supabase Shadow.

Até isso ocorrer, não importar dados reais, não conectar banco de produção e não apresentar o serviço como pronto para operação condominial.

## Limites do plano gratuito

O Render Free pode suspender o serviço após inatividade, apresentar retomada lenta e não oferece disponibilidade contínua. O serviço é temporário para homologação, não uma garantia de produção.

## Estado

- Blueprint versionado: preparado.
- Blueprint Render: criado na conta conectada, com sincronização automática desativada e sem recursos provisionados.
- Serviço Render: ainda não criado; o primeiro plano de sincronização não foi aprovado.
- Conexão Render/conta: confirmada; nenhuma publicação foi autorizada.
- Banco Supabase: sem alterações.
- Deploy: não executado.
- Dados reais: não utilizados.
