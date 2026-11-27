{#
  Usa exactamente el esquema configurado (+schema: gold_hospital) en lugar
  del comportamiento por defecto de dbt (<esquema_objetivo>_<personalizado>).
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
