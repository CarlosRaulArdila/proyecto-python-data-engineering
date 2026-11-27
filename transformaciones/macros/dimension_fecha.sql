{#
  Dimensión de fechas continua entre la primera y la última fecha de una
  columna de origen (sin huecos, para series de tiempo en BI).
#}
{% macro dimension_fecha(relacion, columna) %}
with limites as (
    select min({{ columna }})::date as desde, max({{ columna }})::date as hasta
    from {{ relacion }}
),
dias as (
    select generate_series(desde, hasta, interval '1 day')::date as fecha
    from limites
    where desde is not null
)
select
    to_char(fecha, 'YYYYMMDD')::int                              as fecha_key,
    fecha,
    extract(year from fecha)::int                                 as anio,
    extract(quarter from fecha)::int                              as trimestre,
    extract(month from fecha)::int                                as mes,
    (array['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto',
           'Septiembre','Octubre','Noviembre','Diciembre'])[extract(month from fecha)::int]
                                                                  as nombre_mes,
    extract(day from fecha)::int                                  as dia,
    extract(isodow from fecha)::int                               as dia_semana,
    (array['Lunes','Martes','Miércoles','Jueves','Viernes','Sábado','Domingo'])[extract(isodow from fecha)::int]
                                                                  as nombre_dia,
    extract(isodow from fecha) in (6, 7)                          as es_fin_de_semana
from dias
{% endmacro %}
