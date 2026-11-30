-- Un producto pertenece a una categoría; si cambiara de categoría se toma
-- la más reciente (dimensión tipo 1).
select distinct on (producto)
    {{ clave_sustituta(['producto']) }}  as producto_key,
    producto                              as nombre_producto,
    categoria
from {{ ref('stg_ventas__pedidos') }}
order by producto, fecha_actualizacion desc
