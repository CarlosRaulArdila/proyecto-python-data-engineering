select distinct
    {{ clave_sustituta(['tecnica_anestesica']) }} as tecnica_key,
    tecnica_anestesica                            as nombre_tecnica
from {{ ref('stg_hospital__procedimientos') }}
