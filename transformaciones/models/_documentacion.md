{% docs clave_sustituta %}
Clave sustituta: `md5` de la clave natural. Es estable entre ejecuciones, así que
los tableros y los cruces no se rompen al reconstruir las tablas.
{% enddocs %}

{% docs fecha_actualizacion %}
Momento en que el motor ETL insertó o actualizó el registro en Silver (UPSERT).
Los hechos se cargan de forma incremental a partir de esta columna.
{% enddocs %}

{% docs dim_fecha %}
Calendario continuo, sin huecos, entre la primera y la última fecha de los datos.
Permite agrupar por año, trimestre, mes o día de la semana y mostrar los días sin
actividad.
{% enddocs %}

{% docs fecha_key %}Fecha como entero `AAAAMMDD` (clave de la dimensión de fecha).{% enddocs %}
{% docs fecha %}Fecha del calendario.{% enddocs %}
{% docs anio %}Año.{% enddocs %}
{% docs trimestre %}Trimestre del año (1 a 4).{% enddocs %}
{% docs mes %}Mes (1 a 12).{% enddocs %}
{% docs nombre_mes %}Nombre del mes en español.{% enddocs %}
{% docs dia %}Día del mes.{% enddocs %}
{% docs dia_semana %}Día de la semana ISO: 1 = lunes … 7 = domingo.{% enddocs %}
{% docs nombre_dia %}Nombre del día en español.{% enddocs %}
{% docs es_fin_de_semana %}Verdadero si es sábado o domingo.{% enddocs %}
