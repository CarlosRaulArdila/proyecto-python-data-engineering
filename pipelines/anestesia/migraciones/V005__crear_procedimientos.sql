-- ============================================================
-- V005 - Tabla de destino: procedimientos
-- ------------------------------------------------------------
-- GENERADA por python -m src.nuevo_pipeline desde el esquema de
-- config.yaml. Si ya se aplicó, no la edite: los cambios van en
-- una migración nueva (V007__...).
-- ============================================================

CREATE TABLE IF NOT EXISTS {{esquema}}.procedimientos (
    id                        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    registro_id               VARCHAR(20) NOT NULL,
    numero_historia           CHAR(64) NOT NULL,
    fecha                     DATE NOT NULL,
    clinica                   VARCHAR(60) NOT NULL,
    especialidad              VARCHAR(60) NOT NULL,
    tipo_procedimiento        VARCHAR(150) NOT NULL,
    anestesiologo             VARCHAR(80) NOT NULL,
    cirujano                  VARCHAR(80),
    tecnica_anestesica        VARCHAR(150),
    asa                       VARCHAR(5),
    urgencia                  BOOLEAN,
    edad_paciente             INTEGER,
    peso_kg                   INTEGER,
    altura_cm                 INTEGER,
    alergias                  VARCHAR(300),
    antecedentes_medicos      VARCHAR(500),
    antecedentes_quirurgicos  VARCHAR(500),
    tratamiento               VARCHAR(500),
    hora_inicio               VARCHAR(5),
    hora_salida               VARCHAR(5),
    tiempo_estancia           VARCHAR(5),
    incidencia_pre            BOOLEAN,
    tipo_incidencia_pre       VARCHAR(300),
    incidencia_clinica        BOOLEAN,
    tipo_incidencia_clinica   VARCHAR(300),
    no_conformidad            BOOLEAN,
    comentario_no_conformidad VARCHAR(500),
    incidencia_domicilio      BOOLEAN,
    tipo_incidencia_domicilio VARCHAR(300),
    asistencia_hospitalaria   BOOLEAN,
    requirio_cirugia          BOOLEAN,
    revisado                  BOOLEAN,
    fecha_control             DATE,
    observaciones             VARCHAR(1000),
    estado                    VARCHAR(40),
    origen                    TEXT NOT NULL,
    fecha_creacion            TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    fecha_actualizacion       TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_procedimientos_clave_negocio UNIQUE (registro_id, origen)
);

CREATE INDEX IF NOT EXISTS ix_procedimientos_fecha
    ON {{esquema}}.procedimientos (fecha);

CREATE INDEX IF NOT EXISTS ix_procedimientos_fecha_control
    ON {{esquema}}.procedimientos (fecha_control);
