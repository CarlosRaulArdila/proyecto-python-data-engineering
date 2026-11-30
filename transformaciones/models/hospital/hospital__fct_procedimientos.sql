-- Hechos: un procedimiento por fila. Carga incremental: en cada ejecución
-- solo se procesan los registros insertados o actualizados en Silver desde
-- la última vez (columna fecha_actualizacion del UPSERT).
{{
    config(
        materialized='incremental',
        unique_key='procedimiento_key',
        incremental_strategy='delete+insert',
        on_schema_change='append_new_columns'
    )
}}

select
    {{ clave_sustituta(['numero_historia', 'fecha', 'hospital']) }} as procedimiento_key,
    numero_historia                                     as paciente_id,
    to_char(fecha, 'YYYYMMDD')::int                     as fecha_key,
    {{ clave_sustituta(['hospital']) }}                 as hospital_key,
    {{ clave_sustituta(['especialidad']) }}             as especialidad_key,
    {{ clave_sustituta(['tecnica_anestesica']) }}       as tecnica_key,
    edad,
    case
        when edad < 18 then '0-17'
        when edad < 40 then '18-39'
        when edad < 60 then '40-59'
        else '60+'
    end                                                 as grupo_etario,
    duracion_minutos,
    round(duracion_minutos / 60.0, 2)                   as duracion_horas,
    fecha_actualizacion
from {{ ref('stg_hospital__procedimientos') }}

{% if is_incremental() %}
where fecha_actualizacion > (
    select coalesce(max(fecha_actualizacion), '1900-01-01'::timestamptz) from {{ this }}
)
{% endif %}
