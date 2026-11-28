# Hospedagem Vercel — Bravo Shadow

## Configuração do projeto

- Repositório: `bravopinhais/bravopinhais`
- Branch: `bravo-shadow`
- Diretório raiz do projeto Vercel: raiz do repositório.
- Framework: FastAPI.
- Entrypoint: `main.py` na raiz, com configuração em `pyproject.toml`.
- Dependências: `requirements.txt` na raiz.

## Segurança

O entrypoint raiz mantém a API bloqueada (HTTP 503) enquanto não estiverem configuradas todas as variáveis `BRAVO_STORAGE_BACKEND=postgres`, `BRAVO_DATABASE_URL` e `GOOGLE_CLIENT_ID`. A ausência de configuração não pode resultar em fallback para armazenamento em memória.

A prévia Vercel deve ser usada apenas para homologação isolada. Não aplicar migrations no Supabase hospedado, não importar dados reais e não promover a produção antes da homologação ponta a ponta e aprovação explícita.

O preview estático do GitHub Pages continua independente e não hospeda a API.
