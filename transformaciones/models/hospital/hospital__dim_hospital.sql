select distinct
    {{ clave_sustituta(['hospital']) }}     as hospital_key,
    hospital                                as nombre_hospital
from {{ ref('stg_hospital__procedimientos') }}
