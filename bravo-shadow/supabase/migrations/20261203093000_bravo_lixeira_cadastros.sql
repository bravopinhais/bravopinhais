-- Lixeira recuperável para os cadastros operacionais.
-- A remoção mantém a linha e suas referências. O estado anterior é preservado.
ALTER TABLE bravo_shadow.moradores
    ADD COLUMN excluido_em timestamptz,
    ADD COLUMN excluido_por text,
    ADD CONSTRAINT moradores_exclusao_com_autor CHECK (
        (excluido_em IS NULL AND excluido_por IS NULL)
        OR (excluido_em IS NOT NULL AND excluido_por IS NOT NULL AND btrim(excluido_por) <> '')
    );

ALTER TABLE bravo_shadow.fornecedores
    ADD COLUMN excluido_em timestamptz,
    ADD COLUMN excluido_por text,
    ADD CONSTRAINT fornecedores_exclusao_com_autor CHECK (
        (excluido_em IS NULL AND excluido_por IS NULL)
        OR (excluido_em IS NOT NULL AND excluido_por IS NOT NULL AND btrim(excluido_por) <> '')
    );

ALTER TABLE bravo_shadow.empregados
    ADD COLUMN excluido_em timestamptz,
    ADD COLUMN excluido_por text,
    ADD CONSTRAINT empregados_exclusao_com_autor CHECK (
        (excluido_em IS NULL AND excluido_por IS NULL)
        OR (excluido_em IS NOT NULL AND excluido_por IS NOT NULL AND btrim(excluido_por) <> '')
    );

ALTER TABLE bravo_shadow.estoque
    ADD COLUMN excluido_em timestamptz,
    ADD COLUMN excluido_por text,
    ADD CONSTRAINT estoque_exclusao_com_autor CHECK (
        (excluido_em IS NULL AND excluido_por IS NULL)
        OR (excluido_em IS NOT NULL AND excluido_por IS NOT NULL AND btrim(excluido_por) <> '')
    );

ALTER TABLE bravo_shadow.moradores
    ADD COLUMN inativado_em timestamptz,
    ADD COLUMN inativado_por text,
    ADD CONSTRAINT moradores_inativacao_com_autor CHECK (
        (inativado_em IS NULL AND inativado_por IS NULL)
        OR (inativado_em IS NOT NULL AND inativado_por IS NOT NULL AND btrim(inativado_por) <> '')
    );

ALTER TABLE bravo_shadow.fornecedores
    ADD COLUMN inativado_em timestamptz,
    ADD COLUMN inativado_por text,
    ADD CONSTRAINT fornecedores_inativacao_com_autor CHECK (
        (inativado_em IS NULL AND inativado_por IS NULL)
        OR (inativado_em IS NOT NULL AND inativado_por IS NOT NULL AND btrim(inativado_por) <> '')
    );

ALTER TABLE bravo_shadow.empregados
    ADD COLUMN inativado_em timestamptz,
    ADD COLUMN inativado_por text,
    ADD CONSTRAINT empregados_inativacao_com_autor CHECK (
        (inativado_em IS NULL AND inativado_por IS NULL)
        OR (inativado_em IS NOT NULL AND inativado_por IS NOT NULL AND btrim(inativado_por) <> '')
    );
