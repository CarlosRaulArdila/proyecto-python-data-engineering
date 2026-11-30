-- Prueba de negocio: toda duración de procedimiento debe ser mayor que 0.
{{ config(tags=['hospital']) }}

select procedimiento_key, duracion_minutos
from {{ ref('hospital__fct_procedimientos') }}
where duracion_minutos <= 0
