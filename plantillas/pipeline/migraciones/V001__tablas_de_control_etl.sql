-- ============================================================
-- V001 - Tablas de control del motor ETL (auditoría y linaje)
-- ------------------------------------------------------------
-- Genérica: {{esquema}} se reemplaza por base_datos.esquema.
-- Copie este archivo tal cual al crear un proyecto nuevo.
-- ============================================================

CREATE TABLE IF NOT EXISTS {{esquema}}.etl_auditoria (
    id                    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id                UUID          NOT NULL,
    proyecto_id           VARCHAR(100),
    pipeline_id           VARCHAR(100),
    orquestador           VARCHAR(50),
    version_pipeline      VARCHAR(30),
    ambiente              VARCHAR(30),
    estado                VARCHAR(20)   NOT NULL,
    fecha_inicio          TIMESTAMPTZ   NOT NULL DEFAULT CURRENT_TIMESTAMP,
    fecha_fin             TIMESTAMPTZ,
    duracion_segundos     NUMERIC(12, 3),
    registros_extraidos   INTEGER       DEFAULT 0,
    registros_limpios     INTEGER       DEFAULT 0,
    registros_rechazados  INTEGER       DEFAULT 0,
    operaciones_bd        INTEGER       DEFAULT 0,
    archivo_log           TEXT,
    mensaje_error         TEXT
);

CREATE INDEX IF NOT EXISTS ix_etl_auditoria_fecha_inicio
    ON {{esquema}}.etl_auditoria (fecha_inicio DESC);

CREATE INDEX IF NOT EXISTS ix_etl_auditoria_run_id
    ON {{esquema}}.etl_auditoria (run_id);

CREATE TABLE IF NOT EXISTS {{esquema}}.etl_archivos_procesados (
    id               BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pipeline_id      VARCHAR(100) NOT NULL,
    run_id           UUID         NOT NULL,
    fuente           VARCHAR(100) NOT NULL,
    nombre_archivo   TEXT         NOT NULL,
    hash_sha256      CHAR(64)     NOT NULL,
    tamano_bytes     BIGINT,
    registros        INTEGER,
    fecha_registro   TIMESTAMPTZ  NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_etl_archivos_pipeline_hash
    ON {{esquema}}.etl_archivos_procesados (pipeline_id, hash_sha256);

CREATE INDEX IF NOT EXISTS ix_etl_archivos_run_id
    ON {{esquema}}.etl_archivos_procesados (run_id);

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
