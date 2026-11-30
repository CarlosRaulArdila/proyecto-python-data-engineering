# Capa Bronze

## 1. Qué es

Bronze guarda una **copia fiel de cada archivo de origen**, tal como llegó, en
formato Parquet. Sirve para:

- **Reprocesar** sin depender de que los CSV sigan en `raw/`.
- **Auditar** qué llegó exactamente, cuándo y en qué ejecución.
- **Consultar** el histórico de origen con herramientas de lago de datos
  (DuckDB, Spark, Trino) sin pasar por PostgreSQL.

```
raw/ (CSV) ──> Bronze (Parquet, S3) ──> Silver (PostgreSQL) ──> Gold (dbt)
```

## 2. Estructura

```
s3://etl-bronze/<pipeline>/fuente=<fuente>/fecha_ingesta=AAAA-MM-DD/<archivo>__<sha256[:16]>.parquet
```

- Todas las columnas del archivo, como texto, incluidas las que el esquema
  descarta. Los vacíos quedan tal como llegaron.
- Columnas de linaje: `_fuente`, `_archivo`, `_hash_sha256`, `_run_id`,
  `_fecha_ingesta`, `_fila` (número de fila en el archivo original).
- Compresión `zstd` (configurable con `bronze.compresion`).
- **Cada archivo se guarda una sola vez**: la huella SHA-256 va en el nombre y
  un archivo que ya está en Bronze no se vuelve a escribir, aunque la ingesta
  sea `completa`.
- **Datos personales**: las columnas con `seudonimizar: true` también se
  seudonimizan en Bronze.

## 3. Dónde va en el pipeline

Es la tarea `bronze`, justo después de `consolidar`. Si falla (almacenamiento
caído, credenciales inválidas), el pipeline se detiene antes de cargar Silver y
los archivos no se registran como procesados: la siguiente ejecución los reintenta.

## 4. Configuración

```yaml
bronze:
  ruta: "s3://etl-bronze/hospital"   # o una carpeta local: "data/bronze"
```

Credenciales, solo en el entorno (`.env` local o Variables de Airflow):

| Variable | Ejemplo |
|---|---|
| `ETL_S3_ENDPOINT` | `http://localhost:8333` (local) / `http://seaweedfs:8333` (Airflow). Vacío = AWS S3 |
| `ETL_S3_ACCESS_KEY` | usuario de servicio con permisos solo sobre el bucket |
| `ETL_S3_SECRET_KEY` | su secreto |
| `ETL_S3_REGION` | `us-east-1` (por defecto) |

El código usa la API S3 estándar (pyarrow): el mismo `config.yaml` funciona con
SeaweedFS, AWS S3, Ceph o cualquier almacenamiento compatible.

## 5. Almacenamiento: SeaweedFS

La edición comunitaria de MinIO fue archivada en abril de 2026 y ya no publica
imágenes ni parches. El proyecto usa **SeaweedFS** (Apache 2.0, imagen oficial
`chrislusf/seaweedfs`), en un solo contenedor:

- Usuario de servicio con permisos **solo** `Read`, `Write` y `List` sobre el
  bucket `etl-bronze` (archivo de identidades `s3.json`, fuera del repositorio).
- El bucket lo crea el administrador; el motor no puede crear buckets.
- Plantilla de identidades: `infraestructura/seaweedfs/s3.ejemplo.json`. El
  archivo real, con el secreto, va en `~/airflow-docker/secrets/` (fuera de Git).

Arranque (red de Airflow, puerto S3 solo en `127.0.0.1`):

```bash
docker run -d --name seaweedfs --restart unless-stopped \
  --network airflow-docker_default -p 127.0.0.1:8333:8333 \
  -v seaweedfs_datos:/data \
  -v ~/airflow-docker/secrets/seaweedfs_s3.json:/etc/seaweedfs/s3.json:ro \
  chrislusf/seaweedfs:4.53 server -dir=/data -s3 \
  -s3.config=/etc/seaweedfs/s3.json -master.volumeSizeLimitMB=1024

echo "s3.bucket.create -name etl-bronze" | docker exec -i seaweedfs weed shell
```

## 6. Carga inicial

Al activar Bronze en un pipeline incremental, sus archivos ya procesados no
vuelven a pasar por el pipeline. Cópielos una vez con:

```bash
python -m src.bronze --todos
```

Copia todos los archivos configurados que hay en `raw/` y que aún no estén en
Bronze. Los que ya se archivaron fuera de `raw/` no se incluyen.

## 7. Reprocesar desde Bronze

Reconstruye Silver (y Gold) a partir de Bronze, sin los CSV originales:

```bash
python -m src.reprocesar                                  # vista previa
python -m src.reprocesar --fuente "Hospital 1" --desde 2026-11-01 --confirmar
python -m src.reprocesar --confirmar --full-refresh       # todo, y Gold completa
```

- Si un archivo tiene varias versiones en Bronze, usa la más reciente.
- Restaura los Parquet como CSV en una carpeta temporal y ejecuta el pipeline
  normal sin las tareas `bronze` y `registrar_ingesta`; la auditoría lo registra
  con orquestador `reproceso`. La carpeta se borra si todo sale bien.
- Los seudónimos no se vuelven a seudonimizar: el resultado es idéntico.
- Es idempotente (UPSERT por clave de negocio).

## 8. Leer Bronze

```python
import pyarrow.dataset as ds
import pyarrow.fs as pafs

fs = pafs.S3FileSystem(access_key="...", secret_key="...",
                       endpoint_override="localhost:8333", scheme="http")
datos = ds.dataset("etl-bronze/hospital", filesystem=fs, format="parquet",
                   partitioning="hive").to_table().to_pandas()
```
