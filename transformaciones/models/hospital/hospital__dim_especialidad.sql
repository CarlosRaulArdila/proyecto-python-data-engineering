select distinct
    {{ clave_sustituta(['especialidad']) }} as especialidad_key,
    especialidad                            as nombre_especialidad
from {{ ref('stg_hospital__procedimientos') }}
