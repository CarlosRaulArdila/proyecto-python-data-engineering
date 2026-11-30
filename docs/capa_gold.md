# Capa Gold (dbt)

## 1. Qué es

Silver (`public.hospital_registros`, `ventas.pedidos`) guarda los registros
limpios y validados. Gold los organiza en **modelos dimensionales** (estrella)
listos para BI: una tabla de hechos y sus dimensiones por dominio.

| Dominio | Esquema | Hechos | Dimensiones |
|---|---|---|---|
| hospital | `gold_hospital` | `fct_procedimientos` | `dim_hospital`, `dim_especialidad`, `dim_tecnica_anestesica`, `dim_fecha` |
| ventas | `gold_ventas` | `fct_pedidos` | `dim_tienda`, `dim_producto`, `dim_canal`, `dim_cliente`, `dim_fecha` |

## 2. Estructura

```
transformaciones/
├── dbt_project.yml        # esquema Gold por carpeta de modelos
├── profiles.yml           # conexión desde DB_* (sin secretos)
├── macros/                # nombres de esquema/tabla, clave sustituta, dim_fecha
├── models/<dominio>/
│   ├── _fuentes.yml       # tabla Silver de origen
│   ├── stg_<dominio>__*.sql   # staging (efímero: no crea tabla)
│   ├── <dominio>__dim_*.sql
│   ├── <dominio>__fct_*.sql
│   └── _modelos.yml       # pruebas: unique, not_null, relationships...
└── tests/                 # pruebas de negocio (SQL)
```

- Los modelos se nombran `<dominio>__<tabla>` para que dos dominios puedan
  tener una `dim_fecha`; la macro `generate_alias_name` crea la tabla sin el prefijo.
- Las claves sustitutas (`*_key`) son un `md5` de la clave natural: estables
  entre ejecuciones.
- Los hechos son **incrementales** (`delete+insert` por clave): solo se
  reprocesan las filas con `fecha_actualizacion` posterior a la última carga.
  Las dimensiones se reconstruyen completas (son pequeñas).

## 3. Ejecutar

```bash
python -m src.transformar                    # dominio de config.yaml
ETL_CONFIG_PATH=pipelines/ventas/config.yaml python -m src.transformar
python -m src.transformar --seleccion ventas # cualquier selector de dbt
```

`dbt build` crea los modelos y corre sus pruebas de datos; si una prueba falla,
el comando termina con error. En Airflow es la tarea `transformar_gold`, que va
después de `ejecutar_pipeline_etl`: si Gold falla, la carga Silver ya quedó hecha.

Para un reproceso completo de los hechos:

```bash
cd transformaciones
dbt build --select hospital --full-refresh --project-dir . --profiles-dir .
```

## 4. Catálogo y documentación

Cada build genera `data/catalogo/<dominio>.html` y guarda las descripciones como
comentarios en PostgreSQL. Ver [Observabilidad](observabilidad.md).

## 5. Permisos

El administrador crea los esquemas Gold con `etl_service` como dueño
(dbt necesita crear y reemplazar tablas dentro de ellos):

```sql
CREATE SCHEMA IF NOT EXISTS gold_hospital AUTHORIZATION etl_service;
CREATE SCHEMA IF NOT EXISTS gold_ventas AUTHORIZATION etl_service;
```

`etl_service` sigue sin DDL fuera de Gold. Los usuarios de BI deberían tener
solo `USAGE` y `SELECT` sobre los esquemas Gold.

## 6. Agregar Gold a un pipeline nuevo

1. Cree `transformaciones/models/<dominio>/` con `_fuentes.yml`, staging,
   dimensiones, hechos y `_modelos.yml` (use `ventas` como modelo).
2. En `dbt_project.yml`, asigne su esquema: `<dominio>: {+schema: gold_<dominio>}`.
3. Agregue a su `config.yaml`:
   ```yaml
   transformaciones:
     seleccion: "<dominio>"
   ```
4. Cree el esquema Gold (sección 4). La fábrica agrega la tarea `transformar_gold`.
