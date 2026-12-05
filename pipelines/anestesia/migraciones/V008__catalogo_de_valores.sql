-- ============================================================
-- V008 - Catálogo de valores (nombres de cirujanos unificados)
-- ============================================================

-- ------------------------------------------------------------
-- Catálogos de valores (src/catalogos.py): clave normalizada
-- (sin tildes, mayúsculas ni signos) -> escritura correcta.
--   origen: configuracion (config.yaml) | aprendido (primera
--   escritura de un valor nuevo) | manual (corrección a mano;
--   config.yaml no la pisa).
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS {{esquema}}.etl_catalogo_valores (
    catalogo             VARCHAR(60)  NOT NULL,
    clave                TEXT         NOT NULL,
    valor                TEXT         NOT NULL,
    origen               VARCHAR(20)  NOT NULL DEFAULT 'aprendido'
                         CHECK (origen IN ('configuracion', 'aprendido', 'manual')),
    sugerencia           TEXT,
    fecha_registro       TIMESTAMPTZ  NOT NULL DEFAULT CURRENT_TIMESTAMP,
    fecha_actualizacion  TIMESTAMPTZ  NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (catalogo, clave)
);

-- Valores aprendidos para revisar: los que se parecen a uno conocido
-- primero (posibles errores de escritura).
CREATE OR REPLACE VIEW {{esquema}}.vw_etl_catalogo_revision AS
SELECT
    catalogo,
    valor        AS valor_nuevo,
    sugerencia   AS parece_ser,
    clave,
    fecha_registro
FROM {{esquema}}.etl_catalogo_valores
WHERE origen = 'aprendido'
ORDER BY (sugerencia IS NULL), catalogo, valor;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'etl_service') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE ON {{esquema}}.etl_catalogo_valores TO etl_service';
        EXECUTE 'GRANT SELECT ON {{esquema}}.vw_etl_catalogo_revision TO etl_service';
    END IF;
END
$$;
