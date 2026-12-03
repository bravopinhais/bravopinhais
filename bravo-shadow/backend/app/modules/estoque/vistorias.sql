-- Proposta de migração aditiva; revisar e executar apenas em ambiente homologado.
BEGIN;
CREATE TABLE IF NOT EXISTS bravo_shadow.vistorias_estoque (
    id uuid PRIMARY KEY,
    criado_em timestamptz NOT NULL DEFAULT now(),
    criado_por text NOT NULL CHECK (length(btrim(criado_por)) > 0),
    setor text NOT NULL CHECK (length(btrim(setor)) BETWEEN 1 AND 120),
    data_vistoria date NOT NULL,
    tipo text NOT NULL CHECK (tipo IN ('Entrega antes do uso', 'Devolução após o uso', 'Conferência de rotina')),
    morador text NOT NULL DEFAULT '' CHECK (length(morador) <= 120),
    unidade text NOT NULL DEFAULT '' CHECK (length(unidade) <= 60),
    evento text NOT NULL DEFAULT '' CHECK (length(evento) <= 120),
    observacoes text NOT NULL DEFAULT '' CHECK (length(observacoes) <= 1200),
    itens jsonb NOT NULL CHECK (CASE WHEN jsonb_typeof(itens) = 'array' THEN jsonb_array_length(itens) BETWEEN 1 AND 500 ELSE false END)
);
CREATE INDEX IF NOT EXISTS vistorias_estoque_data_idx
    ON bravo_shadow.vistorias_estoque (data_vistoria DESC, criado_em DESC, id);
ALTER TABLE bravo_shadow.vistorias_estoque ENABLE ROW LEVEL SECURITY;
ALTER TABLE bravo_shadow.vistorias_estoque FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE bravo_shadow.vistorias_estoque FROM PUBLIC, anon, authenticated, service_role;
-- Grants and policies for the dedicated backend role must be reviewed against
-- the actual role configuration in homologation before enabling the API.
CREATE TABLE IF NOT EXISTS bravo_shadow.modelos_vistoria_estoque (
    id uuid PRIMARY KEY,
    criado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    criado_por text NOT NULL CHECK (length(btrim(criado_por)) > 0),
    atualizado_por text NOT NULL CHECK (length(btrim(atualizado_por)) > 0),
    nome text NOT NULL CHECK (length(btrim(nome)) BETWEEN 1 AND 120),
    setor text NOT NULL CHECK (length(btrim(setor)) BETWEEN 1 AND 120),
    tipo text NOT NULL CHECK (tipo IN ('Entrega antes do uso', 'Devolução após o uso', 'Conferência de rotina')),
    produtos jsonb NOT NULL CHECK (CASE WHEN jsonb_typeof(produtos) = 'array' THEN jsonb_array_length(produtos) BETWEEN 1 AND 500 ELSE false END),
    ativo boolean NOT NULL DEFAULT true
);
CREATE INDEX IF NOT EXISTS modelos_vistoria_setor_idx
    ON bravo_shadow.modelos_vistoria_estoque (setor, nome, id) WHERE ativo;
ALTER TABLE bravo_shadow.modelos_vistoria_estoque ENABLE ROW LEVEL SECURITY;
ALTER TABLE bravo_shadow.modelos_vistoria_estoque FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE bravo_shadow.modelos_vistoria_estoque FROM PUBLIC, anon, authenticated, service_role;
-- Validar grants/policies exclusivos do backend durante homologação.
COMMIT;
