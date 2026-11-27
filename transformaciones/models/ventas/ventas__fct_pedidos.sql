{{
    config(
        materialized='incremental',
        unique_key='pedido_key',
        incremental_strategy='delete+insert',
        on_schema_change='append_new_columns'
    )
}}

select
    {{ clave_sustituta(['pedido_id', 'tienda']) }}  as pedido_key,
    pedido_id,
    to_char(fecha, 'YYYYMMDD')::int                 as fecha_key,
    {{ clave_sustituta(['tienda']) }}               as tienda_key,
    {{ clave_sustituta(['producto']) }}             as producto_key,
    {{ clave_sustituta(['canal']) }}                as canal_key,
    {{ clave_sustituta(['cliente_id']) }}           as cliente_key,
    cantidad,
    precio_unitario,
    (cantidad * precio_unitario)::numeric(16, 2)    as importe,
    fecha_actualizacion
from {{ ref('stg_ventas__pedidos') }}

{% if is_incremental() %}
where fecha_actualizacion > (
    select coalesce(max(fecha_actualizacion), '1900-01-01'::timestamptz) from {{ this }}
)
{% endif %}
