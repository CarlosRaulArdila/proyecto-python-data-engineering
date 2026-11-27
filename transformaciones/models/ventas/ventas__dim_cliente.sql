select
    {{ clave_sustituta(['cliente_id']) }}  as cliente_key,
    cliente_id,
    min(fecha)                             as primera_compra,
    max(fecha)                             as ultima_compra
from {{ ref('stg_ventas__pedidos') }}
group by cliente_id
