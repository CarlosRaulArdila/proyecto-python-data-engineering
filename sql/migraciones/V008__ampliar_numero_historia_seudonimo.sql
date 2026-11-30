-- ============================================================
-- V008 - Seudonimización de numero_historia (Ley 1581 de 2012)
-- ------------------------------------------------------------
-- El número de historia clínica se guarda como seudónimo
-- HMAC-SHA256 (64 caracteres hexadecimales) en lugar del valor
-- en claro. Se amplía la columna para que quepa.
--
-- Los datos que ya estaban cargados se convierten una sola vez con:
--     python -m src.seudonimizacion --convertir
-- ============================================================

ALTER TABLE public.hospital_registros
    ALTER COLUMN numero_historia TYPE VARCHAR(64);

COMMENT ON COLUMN public.hospital_registros.numero_historia IS
    'Seudónimo HMAC-SHA256 del número de historia clínica (no reversible sin la clave).';
