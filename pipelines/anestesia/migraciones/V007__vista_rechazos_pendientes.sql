-- ============================================================
-- V007 - Vista de rechazos pendientes de corregir
-- ------------------------------------------------------------
-- vw_etl_rechazos_resumen muestra el historial; esta vista solo
-- lo que sigue sin corregir en las hojas.
-- ============================================================

-- ------------------------------------------------------------
-- Rechazos PENDIENTES: solo los de la última vez que se procesó
-- cada fuente. Al corregir el origen y reprocesar sin errores,
-- desaparecen (el historial completo sigue en etl_rechazos).
-- ------------------------------------------------------------
CREATE OR REPLACE VIEW {{esquema}}.vw_etl_rechazos_pendientes AS
WITH ultimo_proceso AS (
    SELECT DISTINCT ON (pipeline_id, fuente)
        pipeline_id, fuente, run_id
    FROM {{esquema}}.etl_archivos_procesados
    ORDER BY pipeline_id, fuente, fecha_registro DESC, id DESC
)
SELECT
    r.pipeline_id,
    r.fuente,
    r.tipo,
    r.motivo,
    r.registro,
    r.fecha_registro,
    r.run_id
FROM {{esquema}}.etl_rechazos r
JOIN ultimo_proceso u
  ON u.pipeline_id = r.pipeline_id
 AND u.fuente = r.fuente
 AND u.run_id = r.run_id;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'etl_service') THEN
        EXECUTE 'GRANT SELECT ON {{esquema}}.vw_etl_rechazos_pendientes TO etl_service';
    END IF;
END
$$;
