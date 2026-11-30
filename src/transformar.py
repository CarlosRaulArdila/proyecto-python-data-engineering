"""
Capa Gold: ejecuta los modelos dbt del dominio del pipeline.

Lee la sección `transformaciones` de config.yaml:

    transformaciones:
      seleccion: "hospital"     # selector de dbt (carpeta models/hospital)
      catalogo: "data/catalogo" # opcional; false para no generarlo

y ejecuta `dbt build` (modelos + pruebas de datos) sobre el proyecto de
transformaciones/, con la misma conexión que el motor (variables DB_*).

En Airflow es la tarea `transformar_gold`, que va después de cargar Silver:
si falla, la carga Silver ya está hecha y no se repite.

Después de un build exitoso genera el catálogo navegable (dbt docs) en un solo
archivo HTML: <catalogo>/<seleccion>.html, con cada tabla, columna, prueba y el
linaje desde Silver hasta Gold. Si el catálogo falla, solo se avisa: los datos
ya quedaron construidos.

Uso:
    python -m src.transformar
    python -m src.transformar --seleccion ventas
"""

import argparse
import logging
import os
import shutil
from pathlib import Path

from src.configuracion import BASE_DIR, CONFIG

logger = logging.getLogger(__name__)

DIRECTORIO_DBT = BASE_DIR / "transformaciones"


def seleccion_configurada(config: dict = CONFIG) -> str | None:
    transformaciones = config.get("transformaciones") or {}
    seleccion = transformaciones.get("seleccion")

    if transformaciones and not seleccion:
        raise ValueError("transformaciones.seleccion es obligatoria si existe la sección.")

    return seleccion


def destino_catalogo(seleccion: str, config: dict = CONFIG) -> Path | None:
    """Ruta del HTML del catálogo, o None si está desactivado."""

    from src.configuracion import resolver_ruta

    carpeta = (config.get("transformaciones") or {}).get("catalogo", "data/catalogo")

    if carpeta is False or carpeta in ("", None):
        return None

    return resolver_ruta(str(carpeta)) / f"{seleccion}.html"


def generar_catalogo(seleccion: str, destino: Path) -> Path:
    """dbt docs generate --static y copia del HTML autocontenido al destino."""

    from dbt.cli.main import dbtRunner

    resultado = dbtRunner().invoke([
        "docs", "generate", "--static", "--select", seleccion,
        "--project-dir", str(DIRECTORIO_DBT), "--profiles-dir", str(DIRECTORIO_DBT),
        "--no-use-colors",
    ])

    if not resultado.success:
        raise RuntimeError(f"dbt docs generate falló: {resultado.exception or 'ver log'}")

    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(".tmp")
    shutil.copyfile(DIRECTORIO_DBT / "target" / "static_index.html", temporal)
    os.replace(temporal, destino)  # atómico: nunca queda un catálogo a medias

    logger.info("Catálogo de datos (%s): %s", seleccion, destino)
    return destino


def argumentos_dbt(seleccion: str, completo: bool = False) -> list[str]:
    argumentos = [
        "build",
        "--select",
        seleccion,
        "--project-dir",
        str(DIRECTORIO_DBT),
        "--profiles-dir",
        str(DIRECTORIO_DBT),
        "--no-use-colors",
    ]

    if completo:
        argumentos.append("--full-refresh")  # reconstruye también los hechos incrementales

    return argumentos


def ejecutar_transformaciones(seleccion: str, completo: bool = False) -> dict:
    """Ejecuta dbt build y devuelve un resumen. Lanza RuntimeError si algo falla."""

    # Carga .env (DB_*) para que dbt lea la misma conexión que el motor
    from dbt.cli.main import dbtRunner

    import src.conexion_db  # noqa: F401

    logger.info("Ejecutando dbt build --select %s", seleccion)

    resultado = dbtRunner().invoke(argumentos_dbt(seleccion, completo))

    if resultado.exception is not None:
        raise RuntimeError(f"dbt no pudo ejecutarse: {resultado.exception}")

    conteo: dict[str, int] = {}

    for nodo in resultado.result or []:
        estado = str(nodo.status).lower()
        conteo[estado] = conteo.get(estado, 0) + 1

    logger.info("Resultado de dbt (%s): %s", seleccion, conteo)

    if not resultado.success:
        fallidos = [
            nodo.node.name
            for nodo in resultado.result or []
            if str(nodo.status).lower() in {"error", "fail"}
        ]
        raise RuntimeError(f"dbt build falló en: {', '.join(fallidos) or 'ver log'}")

    return conteo


def main(argumentos: list[str] | None = None) -> int:
    from src.registro_logs import configurar_logging

    parser = argparse.ArgumentParser(description="Ejecuta la capa Gold (dbt).")
    parser.add_argument("--seleccion", help="Selector de dbt (por defecto, el de config.yaml)")
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="Reconstruye todo, incluidos los hechos incrementales",
    )
    args = parser.parse_args(argumentos)

    configurar_logging()

    try:
        seleccion = args.seleccion or seleccion_configurada()
    except ValueError:
        logger.exception("Configuración de transformaciones inválida")
        return 1

    if not seleccion:
        logger.info("El pipeline no tiene sección 'transformaciones': no hay capa Gold.")
        return 0

    try:
        ejecutar_transformaciones(seleccion, args.full_refresh)
    except Exception:
        logger.exception("La capa Gold falló")
        return 1

    destino = destino_catalogo(seleccion)

    if destino:
        try:
            generar_catalogo(seleccion, destino)
        except Exception:
            logger.warning("No se pudo generar el catálogo de datos", exc_info=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
