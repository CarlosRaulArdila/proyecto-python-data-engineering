{{
    config(
        materialized='incremental',
        unique_key='procedimientos_key',
        incremental_strategy='delete+insert',
        on_schema_change='append_new_columns'
    )
}}

-- Punto de partida generado desde el esquema: agregue aquí claves hacia
-- dimensiones y medidas calculadas (ver models/ventas como ejemplo).
select
    {{ clave_sustituta(['registro_id', 'origen']) }} as procedimientos_key,
    to_char(fecha, 'YYYYMMDD')::int as fecha_key,
    registro_id,
    numero_historia,
    fecha,
    clinica,
    especialidad,
    tipo_procedimiento,
    anestesiologo,
    cirujano,
    tecnica_anestesica,
    asa,
    urgencia,
    edad_paciente,
    peso_kg,
    altura_cm,
    alergias,
    antecedentes_medicos,
    antecedentes_quirurgicos,
    tratamiento,
    hora_inicio,
    hora_salida,
    tiempo_estancia,
    incidencia_pre,
    tipo_incidencia_pre,
    incidencia_clinica,
    tipo_incidencia_clinica,
    no_conformidad,
    comentario_no_conformidad,
    incidencia_domicilio,
    tipo_incidencia_domicilio,
    asistencia_hospitalaria,
    requirio_cirugia,
    revisado,
    fecha_control,
    observaciones,
    estado,
    origen,
    fecha_actualizacion
from {{ ref('stg_anestesia__procedimientos') }}

{% if is_incremental() %}
where fecha_actualizacion > (
    select coalesce(max(fecha_actualizacion), '1900-01-01'::timestamptz) from {{ this }}
)
{% endif %}
