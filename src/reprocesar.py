"""
Reproceso desde la capa Bronze.

Reconstruye Silver (y Gold, si el pipeline la tiene) a partir de las copias en
Parquet de Bronze, sin necesitar los CSV originales:

    python -m src.reprocesar                          # muestra qué se reprocesaría
    python -m src.reprocesar --confirmar              # todo Bronze
    python -m src.reprocesar --fuente "Hospital 1" --desde 2026-11-01 --hasta 2026-11-30 --confirmar
    python -m src.reprocesar --confirmar --full-refresh   # y reconstruye Gold completa

Cómo funciona:
1. Selecciona los Parquet por fuente y fecha de ingesta. Si un mismo archivo de
   origen tiene varias versiones (ingesta `completa` con archivos que cambian),
   usa la más reciente.
2. Los restaura como CSV en una carpeta temporal (data/reproceso/...), con las
   columnas originales. Los datos personales ya vienen seudonimizados y no se
   vuelven a seudonimizar.
3. Ejecuta el pipeline normal sobre esa carpeta (modo `completa`), sin las tareas
   `bronze` y `registrar_ingesta`: no duplica Bronze ni altera el linaje de los
   archivos originales. La auditoría registra la ejecución con orquestador `reproceso`.
4. Si el pipeline tiene `transformaciones`, ejecuta la capa Gold.

Es idempotente: la carga Silver es un UPSERT por clave de negocio.
"""

import argparse
import copy
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from src.configuracion import BASE_DIR, CONFIG, resolver_ruta

logger = logging.getLogger(__name__)

TAREAS_EXCLUIDAS = {
    "src.extraccion", "src.bronze", "src.ingesta:registrar_ingesta", "src.frescura"
}
PATRON_OBJETO = re.compile(
    r"fuente=(?P<fuente>[^/]+)/fecha_ingesta=(?P<fecha>\d{4}-\d{2}-\d{2})/"
    r"(?P<archivo>.+)__(?P<huella>[0-9a-f]{16})\.parquet$"
)


@dataclass(frozen=True)
class ObjetoBronze:
    ruta: str
    fuente: str          # nombre de carpeta (nombre_seguro de la fuente)
    fecha: date
    huella: str


# ---------------------------------------------------------------
# Selección
# ---------------------------------------------------------------

def listar_objetos(fs, base: str) -> list[ObjetoBronze]:
    import pyarrow.fs as pafs

    objetos = []

    for info in fs.get_file_info(pafs.FileSelector(base, recursive=True, allow_not_found=True)):
        coincide = PATRON_OBJETO.search(info.path)

        if info.type == pafs.FileType.File and coincide:
            objetos.append(ObjetoBronze(
                ruta=info.path,
                fuente=coincide["fuente"],
                fecha=date.fromisoformat(coincide["fecha"]),
                huella=coincide["huella"],
            ))

    return objetos


def seleccionar(
    objetos: list[ObjetoBronze],
    fuentes: list[str] | None = None,
    desde: date | None = None,
    hasta: date | None = None,
) -> list[ObjetoBronze]:
    from src.bronze import nombre_seguro

    carpetas = {nombre_seguro(f) for f in fuentes} if fuentes else None

    return sorted(
        (
            o for o in objetos
            if (carpetas is None or o.fuente in carpetas)
            and (desde is None or o.fecha >= desde)
            and (hasta is None or o.fecha <= hasta)
        ),
        key=lambda o: (o.fuente, o.fecha, o.ruta),
    )


# ---------------------------------------------------------------
# Restauración
# ---------------------------------------------------------------

def restaurar(fs, objetos: list[ObjetoBronze], destino) -> dict[str, int]:
    """
    Escribe cada Parquet como CSV: <fuente>__<archivo original>.csv (también los que
    venían de Excel, Google Sheets o SharePoint). Si hay varias versiones del mismo
    archivo, la más reciente (los objetos vienen ordenados por fecha) reemplaza a
    las anteriores. Devuelve {archivo: filas}.
    """

    import pyarrow.parquet as pq

    from src.bronze import nombre_seguro

    restaurados: dict[str, int] = {}

    for objeto in objetos:
        with fs.open_input_file(objeto.ruta) as entrada:
            tabla = pq.read_table(entrada)

        if not tabla.num_rows:
            logger.warning("Bronze: %s está vacío; se omite.", objeto.ruta)
            continue

        fuente = tabla.column("_fuente")[0].as_py()
        original = Path(tabla.column("_archivo")[0].as_py()).stem
        archivo = f"{nombre_seguro(fuente)}__{original}.csv"

        originales = [c for c in tabla.column_names if not c.startswith("_")]
        df = tabla.select(originales).to_pandas()
        df.to_csv(destino / archivo, index=False, encoding="utf-8")
        restaurados[archivo] = len(df)

    return restaurados


def config_de_reproceso(config: dict, carpeta) -> dict:
    """Copia de la configuración que lee la carpeta restaurada."""

    nueva = copy.deepcopy(config)
    rutas = nueva.setdefault("rutas", {})
    rutas["raw"] = str(carpeta / "raw")
    rutas["processed"] = str(carpeta / "processed")
    rutas["rejected"] = str(carpeta / "rejected")
    rutas["logs"] = str(resolver_ruta(config["rutas"]["logs"]))

    nueva.setdefault("ingesta", {})["modo"] = "completa"

    # Todas las fuentes se leen como los CSV restaurados (<fuente>__*.csv),
    # sin importar si venían de Excel, Google Sheets o SharePoint
    from src.bronze import nombre_seguro

    nueva["fuentes"] = [
        {"nombre": f["nombre"], "patron": f"{nombre_seguro(f['nombre'])}__*.csv"}
        for f in config.get("fuentes", [])
    ]
    nueva["pipeline"]["tareas"] = [
        tarea for tarea in config["pipeline"]["tareas"]
        if tarea["modulo"] not in TAREAS_EXCLUIDAS
        and f"{tarea['modulo']}:{tarea['funcion']}" not in TAREAS_EXCLUIDAS
    ]
    return nueva


def ejecutar_modulo(modulo: str, ruta_config, argumentos: list[str] | None = None) -> int:
    entorno = {
        **os.environ, "ETL_CONFIG_PATH": str(ruta_config), "ETL_ORCHESTRATOR": "reproceso"
    }
    return subprocess.run(
        [sys.executable, "-m", modulo, *(argumentos or [])], cwd=BASE_DIR, env=entorno
    ).returncode


# ---------------------------------------------------------------
# Orquestación
# ---------------------------------------------------------------

def reprocesar(
    fuentes: list[str] | None = None,
    desde: date | None = None,
    hasta: date | None = None,
    confirmar: bool = False,
    full_refresh: bool = False,
    config: dict = CONFIG,
) -> int:
    from src.bronze import configuracion_bronze, sistema_de_archivos

    seccion = configuracion_bronze(config)

    if seccion is None:
        raise ValueError("El pipeline no tiene sección 'bronze': no hay desde dónde reprocesar.")

    fs, base = sistema_de_archivos(seccion["ruta"])
    objetos = seleccionar(listar_objetos(fs, base), fuentes, desde, hasta)

    if not objetos:
        logger.warning("No hay archivos en Bronze que cumplan el filtro.")
        return 1

    for objeto in objetos:
        logger.info("  %s | %s | %s", objeto.fuente, objeto.fecha, objeto.ruta.rsplit("/", 1)[-1])

    logger.info("Archivos de Bronze seleccionados: %s", len(objetos))

    if not confirmar:
        logger.info("Vista previa: agregue --confirmar para reprocesar.")
        return 0

    carpeta_base = resolver_ruta(config["rutas"]["processed"]).parent / "reproceso"
    carpeta_base.mkdir(parents=True, exist_ok=True)

    carpeta = Path(tempfile.mkdtemp(prefix="reproceso_", dir=carpeta_base))
    (carpeta / "raw").mkdir()

    restaurados = restaurar(fs, objetos, carpeta / "raw")
    logger.info("Restaurados %s archivos en %s: %s", len(restaurados), carpeta, restaurados)

    ruta_config = carpeta / "config.yaml"
    ruta_config.write_text(
        yaml.safe_dump(config_de_reproceso(config, carpeta), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    codigo = ejecutar_modulo("src.ejecutar_pipeline", ruta_config)

    if codigo == 0 and (config.get("transformaciones") or {}).get("seleccion"):
        codigo = ejecutar_modulo(
            "src.transformar", ruta_config, ["--full-refresh"] if full_refresh else []
        )

    if codigo == 0:
        shutil.rmtree(carpeta, ignore_errors=True)
        logger.info("Reproceso terminado.")
    else:
        logger.error("El reproceso falló. Archivos restaurados para revisar: %s", carpeta)

    return codigo


def main(argumentos: list[str] | None = None) -> int:
    from src.registro_logs import configurar_logging

    parser = argparse.ArgumentParser(description="Reprocesa Silver y Gold desde Bronze.")
    parser.add_argument("--fuente", action="append", help="Nombre de la fuente (repetible)")
    parser.add_argument("--desde", type=date.fromisoformat, help="Fecha de ingesta inicial")
    parser.add_argument("--hasta", type=date.fromisoformat, help="Fecha de ingesta final")
    parser.add_argument("--confirmar", action="store_true", help="Ejecuta (sin esto, vista previa)")
    parser.add_argument("--full-refresh", action="store_true", help="Reconstruye Gold completa")
    args = parser.parse_args(argumentos)

    configurar_logging()

    try:
        return reprocesar(args.fuente, args.desde, args.hasta, args.confirmar, args.full_refresh)
    except Exception:
        logger.exception("El reproceso falló")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
