# Crear un pipeline nuevo

El motor (`src/`) no contiene nada específico de ningún sector. Un pipeline nuevo
es **un archivo de configuración, sus migraciones SQL y sus modelos Gold**, y todo
eso lo genera un comando:

```powershell
python -m src.nuevo_pipeline crear facturacion
# opcional: --esquema finanzas  (esquema de PostgreSQL distinto del nombre)
#           --usuario-servicio etl_service
```

El nombre va en minúsculas, con números o guion bajo (3 a 31 caracteres).

## 1. Qué se genera

```
pipelines/facturacion/
├── config.yaml                         # comentado, con un esquema de ejemplo
├── README.md                           # los pasos siguientes, con los nombres ya puestos
├── datos_ejemplo/origen_a_2026-01-05.csv
└── migraciones/
    ├── V001__tablas_de_control_etl.sql     # auditoría y linaje        (genérica)
    ├── V002__advertencias_auditoria.sql    # umbrales de calidad        (genérica)
    ├── V003__crear_etl_rechazos.sql        # historial de rechazos      (genérica)
    ├── V004__vistas_de_operacion.sql       # vistas para BI             (genérica)
    ├── V005__crear_registros.sql           # tabla Silver  ← GENERADA desde el esquema
    └── V006__permisos_y_esquema_gold.sql   # permisos      ← GENERADA
data/facturacion/raw/                    # con el CSV de ejemplo
transformaciones/models/facturacion/     # dbt: fuente, staging, hechos y dim_fecha
transformaciones/dbt_project.yml         # + esquema_facturacion y gold_facturacion
```

- **V005** traduce el esquema a SQL: `texto` → `VARCHAR(longitud_max)` o `TEXT`
  (`CHAR(64)` si se seudonimiza), `entero` → `INTEGER`, `decimal` → `NUMERIC(18, 4)`,
  `fecha` → `DATE` (con índice), `booleano` → `BOOLEAN`. Las columnas obligatorias son
  `NOT NULL`; se agregan `fecha_creacion`, `fecha_actualizacion` y un `UNIQUE` sobre
  `pipeline.clave_negocio`.
- **V006** da al usuario de servicio solo lo necesario (sin `DELETE` ni DDL) y crea
  `gold_<nombre>`, propiedad de ese usuario para que dbt construya sus tablas. Si el
  rol no existe (pruebas), no hace nada.
- **Gold:** hechos incrementales con clave sustituta de la clave de negocio y
  `fecha_key` hacia `dim_fecha`, con pruebas `unique`, `not_null` y `relationships`.
  Es un punto de partida: agregue dimensiones y medidas como en `models/ventas`.

## 2. Adaptar el contrato

En `pipelines/<nombre>/config.yaml`:

| Sección | Qué definir |
|---|---|
| `fuentes` | `csv`/`excel` con `archivo` o `patron`; `google_sheets` o `sharepoint` (ver [Fuentes](fuentes.md)). |
| `esquema.columnas` | Columnas en orden: `nombre`, `tipo`, `etiqueta`, `obligatoria`, `longitud_max`, `seudonimizar`. Una columna `derivada: true` lleva el nombre de la fuente. |
| `reglas` | `rango`, `valores_permitidos`, `patron`, cada una con su `mensaje`. |
| `pipeline.clave_negocio` | Columnas que identifican un registro (UPSERT en Silver). |
| `base_datos.tabla_destino` | Nombre de la tabla Silver (por defecto `registros`). |
| `calidad`, `frescura`, `orquestacion` | Umbrales, aviso de fuente inactiva y horario. |

Luego regenere desde el esquema:

```powershell
python -m src.nuevo_pipeline generar facturacion
```

`generar` reescribe V005 y V006 y crea los modelos dbt que falten; **nunca pisa un
modelo ya editado**. Una vez aplicada V005 en la base, no la regenere: los cambios
van en una migración nueva (`V007__agregar_columna.sql`).

## 3. Crear las tablas (una vez, como administrador)

En Airflow, la tarea `aplicar_migraciones` usa el usuario de servicio, que no puede
crear esquemas. La primera vez se aplica con el usuario administrador del warehouse:

```powershell
$env:ETL_CONFIG_PATH = "pipelines\facturacion\config.yaml"
python -m src.migrar
```

Después, cada ejecución de Airflow solo comprueba que no haya migraciones pendientes.

## 4. Probar y programar

```powershell
python -m src.ejecutar_pipeline                 # Bronze → Silver
python -m src.transformar --seleccion facturacion   # Gold + catálogo
```

Al publicar el cambio, la fábrica crea el DAG `<nombre>_etl_pipeline` (pausado la
primera vez). Las rutas de datos deben estar dentro de `data/` y `logs/`.

## 5. Pruebas

`tests/test_pipelines_ejemplo.py` valida la configuración de cada carpeta de
`pipelines/`, y `tests/test_nuevo_pipeline.py` el propio generador. Para una prueba
de extremo a extremo, use como modelo `tests/integracion/test_pipeline_ventas.py`.
