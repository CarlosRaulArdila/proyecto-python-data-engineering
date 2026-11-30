-- Prueba de negocio: ningún pedido puede tener importe negativo.
-- dbt la considera fallida si esta consulta devuelve filas.
{{ config(tags=['ventas']) }}

select pedido_key, cantidad, precio_unitario, importe
from {{ ref('ventas__fct_pedidos') }}
where importe < 0
