"""
Capa Bronze: copia fiel de cada archivo de origen, en Parquet.

Cada archivo que entra en una ejecución se guarda una sola vez, tal como llegó
(todas las columnas como texto, incluidas las que el esquema descarta), con
columnas de linaje y particionado por fecha de ingesta:

    <ruta>/fuente=<fuente>/fecha_ingesta=AAAA-MM-DD/<archivo>__<sha256[:16]>.parquet

- Destino: un almacenamiento compatible con S3 (SeaweedFS, AWS S3, Ceph...) o
  una carpeta local, según `bronze.ruta` en config.yaml:

      bronze:
        ruta: "s3://etl-bronze/hospital"   # o "data/bronze"

- Credenciales S3 solo desde el entorno: ETL_S3_ENDPOINT, ETL_S3_ACCESS_KEY,
  ETL_S3_SECRET_KEY y ETL_S3_REGION (opcional).
- Idempotente: el nombre incluye la huella SHA-256; un archivo que ya está en
  Bronze no se vuelve a escribir (en modo de ingesta `completa` se releen todos
  los archivos en cada ejecución, pero Bronze guarda cada uno una sola vez).
- Las columnas con `seudonimizar: true` también se seudonimizan aquí: Bronze
  no guarda datos personales en claro.

Va justo después de la consolidación: si Bronze falla, el pipeline se detiene
antes de cargar y los archivos no se registran como procesados, así que la
siguiente ejecución los reintenta.

Uso manual:
    python -m src.bronze           # archivos de la última consolidación (manifiesto)
    python -m src.bronze --todos   # carga inicial: todos los archivos actuales de raw/
"""

import argparse
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from src.configuracion import BASE_DIR, CONFIG

logger = logging.getLogger(__name__)

COLUMNAS_LINAJE = ["_fuente", "_archivo", "_hash_sha256", "_run_id", "_fecha_ingesta", "_fila"]


# ---------------------------------------------------------------
# Destino
# ---------------------------------------------------------------

def configuracion_bronze(config: dict = CONFIG) -> dict | None:
    seccion = config.get("bronze")

    if not seccion:
        return None

    if not seccion.get("ruta"):
        raise ValueError("bronze.ruta es obligatoria si existe la sección 'bronze'.")

    return seccion


def sistema_de_archivos(ruta: str):
    """Devuelve (filesystem de pyarrow, ruta base dentro de él)."""

    import pyarrow.fs as pafs

    if ruta.startswith("s3://"):
        endpoint = os.getenv("ETL_S3_ENDPOINT", "")
        acceso = os.getenv("ETL_S3_ACCESS_KEY", "")
        secreto = os.getenv("ETL_S3_SECRET_KEY", "")

        if not (acceso and secreto):
            raise ValueError(
                "bronze.ruta es S3 pero faltan ETL_S3_ACCESS_KEY / ETL_S3_SECRET_KEY "
                "en el entorno (.env local o Variables de Airflow)."
            )

        opciones = {
            "access_key": acceso,
            "secret_key": secreto,
            "region": os.getenv("ETL_S3_REGION", "us-east-1"),
            "allow_bucket_creation": False,  # el bucket lo crea el administrador
            "connect_timeout": 10,
            "request_timeout": 60,
        }

        if endpoint:  # S3 compatible (SeaweedFS, Ceph...). Sin endpoint: AWS S3
            partes = urlparse(endpoint if "://" in endpoint else f"http://{endpoint}")
            opciones["endpoint_override"] = partes.netloc
            opciones["scheme"] = partes.scheme

        return pafs.S3FileSystem(**opciones), ruta[len("s3://"):].rstrip("/")

    base = Path(ruta)
    if not base.is_absolute():
        base = BASE_DIR / base

    return pafs.LocalFileSystem(), base.as_posix()


def nombre_seguro(texto: str) -> str:
    """Nombre válido para una carpeta o archivo: sin espacios ni símbolos."""
    return re.sub(r"[^0-9A-Za-z._-]+", "_", texto.strip()).strip("_") or "sin_nombre"


def ruta_objeto(base: str, fuente: str, archivo: str, hash_sha256: str, fecha: str) -> str:
    return (
        f"{base}/fuente={nombre_seguro(fuente)}/fecha_ingesta={fecha}/"
        f"{nombre_seguro(Path(archivo).stem)}__{hash_sha256[:16]}.parquet"
    )


def huellas_existentes(fs, base: str) -> set[str]:
    """Huellas (16 caracteres) de los archivos que ya están en Bronze."""

    import pyarrow.fs as pafs

    try:
        objetos = fs.get_file_info(pafs.FileSelector(base, recursive=True, allow_not_found=True))
    except FileNotFoundError:
        return set()

    huellas = set()

    for objeto in objetos:
        coincide = re.search(r"__([0-9a-f]{16})\.parquet$", objeto.path)
        if objeto.type == pafs.FileType.File and coincide:
            huellas.add(coincide.group(1))

    return huellas


# ---------------------------------------------------------------
# Escritura
# ---------------------------------------------------------------

def tabla_bronze(
    ruta_csv: Path,
    fuente: str,
    hash_sha256: str,
    run_id: str | None,
    fecha_ingesta: datetime,
    seudonimizadas: list[str],
    clave: bytes | None,
    config_fuente: dict | None = None,
    mapa_encabezados=None,
):
    """Lee el archivo (CSV o Excel) sin interpretar nada (todo texto) y añade el linaje."""

    import pyarrow as pa

    from src.fuentes import leer_tabla
    from src.seudonimizacion import seudonimizar_dataframe

    df = leer_tabla(ruta_csv, config_fuente, texto_literal=True)

    presentes = [c for c in seudonimizadas if c in df.columns]
    if mapa_encabezados:  # el encabezado del origen puede ser un alias
        mapa = mapa_encabezados(list(df.columns))
        presentes = [e for e, c in mapa.items() if c in seudonimizadas]
    if presentes:
        df = seudonimizar_dataframe(df, presentes, clave)

    df["_fuente"] = fuente
    df["_archivo"] = ruta_csv.name
    df["_hash_sha256"] = hash_sha256
    df["_run_id"] = run_id or ""
    df["_fecha_ingesta"] = fecha_ingesta.isoformat()
    df["_fila"] = range(1, len(df) + 1)

    esquema = pa.schema(
        [(columna, pa.string()) for columna in df.columns if columna != "_fila"]
        + [("_fila", pa.int64())]
    )

    return pa.Table.from_pandas(df[esquema.names], schema=esquema, preserve_index=False)


def archivos_actuales(config: dict = CONFIG) -> list[dict]:
    """Todos los archivos configurados que hay hoy en raw/ (carga inicial)."""

    from src.configuracion import resolver_ruta
    from src.extraccion import carpeta_aterrizaje
    from src.ingesta import descubrir_archivos, entrada_manifiesto

    raw = resolver_ruta(config["rutas"]["raw"])

    return [
        entrada_manifiesto(archivo, registros=0)
        for archivo in descubrir_archivos(config["fuentes"], raw, carpeta_aterrizaje(config))
    ]


def escribir_bronze(
    contexto: dict | None = None, config: dict = CONFIG, todos: bool = False
) -> dict:
    """Etapa del pipeline: guarda en Bronze los archivos de esta ejecución."""

    import pyarrow.parquet as pq

    from src.esquema import obtener_esquema
    from src.ingesta import leer_manifiesto
    from src.seudonimizacion import obtener_clave

    contexto = contexto or {}
    seccion = configuracion_bronze(config)

    if seccion is None:
        logger.info("El pipeline no tiene sección 'bronze': no se guarda la copia de origen.")
        return {}

    manifiesto = {"archivos": archivos_actuales(config)} if todos else leer_manifiesto()
    archivos = manifiesto.get("archivos", [])
    run_id = contexto.get("run_id") or manifiesto.get("run_id")

    if not archivos:
        logger.info("Bronze: no hay archivos nuevos en esta ejecución.")
        return {"archivos_bronze": 0}

    esquema = obtener_esquema(config)
    seudonimizadas = esquema.seudonimizadas
    clave = obtener_clave(config) if seudonimizadas else None

    fs, base = sistema_de_archivos(seccion["ruta"])
    existentes = huellas_existentes(fs, base)

    zona = ZoneInfo(config.get("orquestacion", {}).get("zona_horaria", "UTC"))
    ahora = datetime.now(zona)
    compresion = seccion.get("compresion", "zstd")

    escritos = omitidos = 0
    por_nombre = {f["nombre"]: f for f in config.get("fuentes", [])}

    for archivo in archivos:
        huella = archivo["hash_sha256"]

        if huella[:16] in existentes:
            omitidos += 1
            continue

        destino = ruta_objeto(
            base, archivo["fuente"], archivo["nombre_archivo"], huella, ahora.date().isoformat()
        )
        tabla = tabla_bronze(
            Path(archivo["ruta"]), archivo["fuente"], huella, run_id, ahora, seudonimizadas, clave,
            config_fuente=por_nombre.get(archivo["fuente"]),
            mapa_encabezados=esquema.mapa_encabezados if esquema.usa_alias else None,
        )

        fs.create_dir(destino.rsplit("/", 1)[0], recursive=True)
        pq.write_table(tabla, destino, filesystem=fs, compression=compresion)

        existentes.add(huella[:16])
        escritos += 1
        logger.info(
            "Bronze: %s (%s filas) -> %s", archivo["nombre_archivo"], tabla.num_rows, destino
        )

    logger.info(
        "Bronze | Archivos de la ejecución: %s | Escritos: %s | Ya estaban: %s",
        len(archivos), escritos, omitidos,
    )

    return {"archivos_bronze": escritos}


def main(argumentos: list[str] | None = None) -> int:
    from src.registro_logs import configurar_logging

    parser = argparse.ArgumentParser(description="Capa Bronze (copia de los archivos de origen).")
    parser.add_argument(
        "--todos",
        action="store_true",
        help="Carga inicial: copia todos los archivos actuales de raw/ que aún no estén",
    )
    args = parser.parse_args(argumentos)

    configurar_logging()

    try:
        escribir_bronze(todos=args.todos)
        return 0
    except Exception:
        logger.exception("La capa Bronze falló")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
