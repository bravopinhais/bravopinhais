ALTER TABLE bravo_shadow.plano_contas
    ADD COLUMN excluido_em timestamptz,
    ADD COLUMN excluido_por text,
    ADD COLUMN inativado_em timestamptz,
    ADD COLUMN inativado_por text,
    ADD CONSTRAINT plano_contas_exclusao_com_autor CHECK (
        (excluido_em IS NULL AND excluido_por IS NULL)
        OR (excluido_em IS NOT NULL AND excluido_por IS NOT NULL AND btrim(excluido_por) <> '')
    ),
    ADD CONSTRAINT plano_contas_inativacao_com_autor CHECK (
        (inativado_em IS NULL AND inativado_por IS NULL)
        OR (inativado_em IS NOT NULL AND inativado_por IS NOT NULL AND btrim(inativado_por) <> '')
    );

-- Os movimentos antigos continuam apontando para sua conta. Contas excluídas
-- não podem receber novos vínculos, inclusive quando a exclusão é simultânea.
CREATE FUNCTION bravo_shadow.validar_lixeira_plano_contas() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF OLD.excluido_em IS NULL AND NEW.excluido_em IS NOT NULL AND EXISTS (
        SELECT 1 FROM bravo_shadow.financeiro WHERE plano_conta_id = OLD.id
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '23514',
            CONSTRAINT = 'plano_contas_lixeira_sem_lancamentos',
            MESSAGE = 'A conta possui lançamentos vinculados.';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION bravo_shadow.validar_vinculo_plano_contas() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    excluida timestamptz;
    inativada timestamptz;
BEGIN
    IF NEW.plano_conta_id IS NULL THEN RETURN NEW; END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.plano_conta_id IS NOT DISTINCT FROM OLD.plano_conta_id THEN RETURN NEW; END IF;
    END IF;
    SELECT excluido_em, inativado_em INTO excluida, inativada
        FROM bravo_shadow.plano_contas WHERE id = NEW.plano_conta_id FOR SHARE;
    IF excluida IS NOT NULL OR inativada IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE = '23503',
            CONSTRAINT = 'financeiro_plano_conta_disponivel',
            MESSAGE = 'A conta selecionada está inativa ou na lixeira.';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION bravo_shadow.validar_lixeira_plano_contas() FROM PUBLIC;
REVOKE ALL ON FUNCTION bravo_shadow.validar_vinculo_plano_contas() FROM PUBLIC;

CREATE TRIGGER plano_contas_verificar_lixeira
    BEFORE UPDATE OF excluido_em ON bravo_shadow.plano_contas
    FOR EACH ROW EXECUTE FUNCTION bravo_shadow.validar_lixeira_plano_contas();
CREATE TRIGGER financeiro_verificar_plano_conta
    BEFORE INSERT OR UPDATE OF plano_conta_id ON bravo_shadow.financeiro
    FOR EACH ROW EXECUTE FUNCTION bravo_shadow.validar_vinculo_plano_contas();
