{#
  Convención: los modelos se nombran <dominio>__<tabla> (nombres únicos en
  todo el proyecto dbt) y la tabla se crea sin el prefijo dentro del
  esquema del dominio:  hospital__dim_fecha  ->  gold_hospital.dim_fecha
#}
{% macro generate_alias_name(custom_alias_name=none, node=none) -%}
    {%- if custom_alias_name -%}
        {{ custom_alias_name | trim }}
    {%- elif '__' in node.name -%}
        {{ node.name.split('__')[-1] | trim }}
    {%- else -%}
        {{ node.name }}
    {%- endif -%}
{%- endmacro %}
