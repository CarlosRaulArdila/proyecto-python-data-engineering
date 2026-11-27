select distinct
    {{ clave_sustituta(['tienda']) }}  as tienda_key,
    tienda                             as nombre_tienda
from {{ ref('stg_ventas__pedidos') }}
