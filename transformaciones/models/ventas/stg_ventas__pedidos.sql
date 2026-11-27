{{ config(materialized='ephemeral') }}

select
    pedido_id,
    fecha::date                       as fecha,
    cliente_id,
    producto,
    categoria,
    cantidad::int                     as cantidad,
    precio_unitario::numeric(14, 2)   as precio_unitario,
    canal,
    tienda_origen                     as tienda,
    fecha_actualizacion
from {{ source('silver_ventas', 'pedidos') }}
