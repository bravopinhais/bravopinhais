-- PROPOSTA PARA REVISÃO, não é migração automática.
-- Executar primeiro em banco descartável. ROLLBACK intencional.
BEGIN;
ALTER TABLE bravo_shadow.financeiro
    ADD COLUMN IF NOT EXISTS competencia date,
    ADD COLUMN IF NOT EXISTS vencimento date,
    ADD COLUMN IF NOT EXISTS liquidacao date,
    ADD COLUMN IF NOT EXISTS situacao text;

ALTER TABLE bravo_shadow.financeiro
    ADD CONSTRAINT financeiro_competencia_mes_chk
        CHECK (competencia IS NULL OR EXTRACT(DAY FROM competencia) = 1),
    ADD CONSTRAINT financeiro_situacao_chk
        CHECK (situacao IS NULL OR situacao IN ('Pendente', 'Liquidado', 'Cancelado')),
    ADD CONSTRAINT financeiro_liquidacao_chk
        CHECK ((situacao IS NOT DISTINCT FROM 'Liquidado') = (liquidacao IS NOT NULL));

-- Mantém todos os lançamentos anteriores, sem backfill fictício.
-- Revisar privilégios do papel de execução e RLS antes de habilitar a API.
-- Não concede acesso a anon, authenticated ou outros papéis.
ROLLBACK;
