-- Capa de preparación (efímera): nombres y tipos estándar sobre Silver.
{{ config(materialized='ephemeral') }}

select
    numero_historia,
    fecha::date                 as fecha,
    hospital_origen             as hospital,
    especialidad,
    tecnica_anestesica,
    edad::int                   as edad,
    duracion_minutos::int       as duracion_minutos,
    fecha_actualizacion
from {{ source('silver_hospital', 'hospital_registros') }}
