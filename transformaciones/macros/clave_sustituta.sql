{#
  Clave sustituta determinista (md5) a partir de una o varias columnas.
  La misma combinación de valores produce siempre la misma clave, por lo
  que hechos y dimensiones se pueden reconstruir por separado.
#}
{% macro clave_sustituta(columnas) -%}
    md5(
        {%- for columna in columnas %}
        coalesce(cast({{ columna }} as text), '∅'){% if not loop.last %} || '|' ||{% endif %}
        {%- endfor %}
    )
{%- endmacro %}
