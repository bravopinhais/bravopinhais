# Avaliação de hospedagem — Bravo Shadow

**Data da revisão:** 2026-11-28  
**Status:** avaliação técnica; nenhuma conta, serviço, domínio, cobrança ou implantação foi criada.

## Arquitetura atual do Shadow

- O backend é FastAPI/Python e serve também os arquivos estáticos do frontend.
- O frontend carrega a configuração pública de autenticação por `/api/v1/auth/config.js`.
- O bootstrap atual exige API same-origin (`window.location.origin`).
- A conexão PostgreSQL é feita pelo backend por meio de variável de ambiente; credenciais de banco não podem chegar ao navegador.
- O banco Supabase selecionado é um PostgreSQL separado; ele não executa automaticamente a API FastAPI.

## Opção investigada: Render Free

A documentação oficial do Render permite hospedar serviços web Python/FastAPI gratuitamente para avaliação, com HTTPS gerenciado e deploy a partir do Git. Porém, a própria documentação determina que instâncias gratuitas não sejam usadas em aplicações de produção.

Limitações relevantes:
- serviço entra em suspensão após 15 minutos sem tráfego;
- a retomada leva aproximadamente um minuto;
- sistema de arquivos local é efêmero;
- serviço pode reiniciar a qualquer momento;
- 750 horas gratuitas por workspace/mês; ao esgotar, serviços gratuitos são suspensos;
- limites de banda e build podem suspender serviços sem método de pagamento;
- banco PostgreSQL gratuito do Render expira após 30 dias.

**Conclusão:** Render Free pode servir apenas para uma homologação descartável com dados sintéticos, nunca como hospedagem definitiva do Bravo nem como armazenamento de dados. O PostgreSQL Supabase existente seria o banco separado; não criar banco Render.

Fontes oficiais:
- https://render.com/docs/free
- https://render.com/hosting/fastapi

## Atenção: limites de uso do GitHub Pages

A documentação oficial do GitHub informa que Pages não se destina nem é permitido como hospedagem gratuita para operar um negócio online ou fornecer software comercial como serviço (SaaS). Também alerta contra o uso para transações confidenciais.

Como o Bravo é um sistema de gestão condominial destinado a usuários e pode ser distribuído como serviço, o uso do GitHub Pages como hospedagem pública operacional precisa ser revisto antes de qualquer ampliação. O repositório GitHub pode continuar sendo usado para código, histórico e CI; isso não significa que Pages seja uma hospedagem adequada para o produto.

Fonte oficial:
- https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits

## Decisão recomendada

1. Não publicar o Bravo operacional no GitHub Pages sem resolver a restrição de uso indicada pelo GitHub.
2. Não adotar Render Free para produção; usar somente se for necessária uma homologação temporária, sintética e isolada.
3. Antes de escolher hospedagem definitiva, comparar uma opção compatível com FastAPI, HTTPS, segredos de servidor, conexão PostgreSQL externa, limites previsíveis e custo efetivamente zero ou aprovado.
4. Não migrar a API para Cloudflare Workers como atalho: isso exigiria reescrita e revisão do backend Python, dos drivers PostgreSQL e da segurança.
5. Manter o projeto Supabase sem alterações até concluir desenho de roles, grants, RLS e migrations cloud-safe.

## Bloqueios mantidos

- Nenhuma implantação, provisionamento, alteração DNS ou ativação de cobrança.
- Nenhuma alteração em `main` ou na aplicação pública atual.
- Nenhuma conexão de produção ou importação de dados reais.
- Nenhuma credencial, chave secreta ou URL privada no frontend.
- Nenhuma abertura de CORS para qualquer origem.

## Próxima etapa

Definir se a próxima homologação será feita em um serviço temporário sem dados reais ou se primeiro será feita uma comparação de alternativas de hospedagem definitiva sem custo. A implantação permanece bloqueada até aprovação explícita.
