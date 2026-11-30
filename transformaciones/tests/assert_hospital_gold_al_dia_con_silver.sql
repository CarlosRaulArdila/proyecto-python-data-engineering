-- Gold debe estar al día con Silver: si Silver tiene registros actualizados
-- después del último que llegó a los hechos, la carga incremental se atrasó.
{{ config(tags=['hospital']) }}

select
    (select max(fecha_actualizacion) from {{ source('silver_hospital', 'hospital_registros') }})  as ultima_en_silver,
    (select max(fecha_actualizacion) from {{ ref('hospital__fct_procedimientos') }}) as ultima_en_gold
where (select max(fecha_actualizacion) from {{ source('silver_hospital', 'hospital_registros') }})
    > (select coalesce(max(fecha_actualizacion), '1900-01-01'::timestamptz)
       from {{ ref('hospital__fct_procedimientos') }})
