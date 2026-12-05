-- ============================================================
-- V006 - Permisos del usuario de servicio y esquema Gold
-- ------------------------------------------------------------
-- GENERADA. etl_service recibe solo lo necesario (sin DELETE ni DDL
-- fuera de gold_anestesia, que le pertenece para que dbt cree tablas).
-- Si el rol no existe (p. ej. en pruebas), no se hace nada.
-- ============================================================

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'etl_service') THEN
        EXECUTE 'GRANT USAGE ON SCHEMA {{esquema}} TO etl_service';
        EXECUTE 'GRANT SELECT, INSERT, UPDATE ON {{esquema}}.procedimientos TO etl_service';
        EXECUTE 'GRANT SELECT, INSERT, UPDATE ON {{esquema}}.etl_auditoria TO etl_service';
        EXECUTE 'GRANT SELECT, INSERT ON {{esquema}}.etl_archivos_procesados TO etl_service';
        EXECUTE 'GRANT SELECT ON {{esquema}}.etl_migraciones TO etl_service';
        EXECUTE 'GRANT SELECT, INSERT ON {{esquema}}.etl_rechazos TO etl_service';
        EXECUTE 'GRANT SELECT ON {{esquema}}.vw_etl_salud, {{esquema}}.vw_etl_ejecuciones, {{esquema}}.vw_etl_calidad_diaria, {{esquema}}.vw_etl_rechazos_resumen, {{esquema}}.vw_etl_linaje TO etl_service';
        EXECUTE 'CREATE SCHEMA IF NOT EXISTS gold_anestesia AUTHORIZATION etl_service';
    ELSE
        RAISE NOTICE 'El rol etl_service no existe: se omiten los permisos';
    END IF;
END
$$;
