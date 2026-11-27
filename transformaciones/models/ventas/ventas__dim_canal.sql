select distinct
    {{ clave_sustituta(['canal']) }}  as canal_key,
    canal                             as nombre_canal
from {{ ref('stg_ventas__pedidos') }}
