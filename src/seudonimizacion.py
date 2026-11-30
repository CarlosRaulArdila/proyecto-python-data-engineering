"""
Seudonimización de datos personales (Ley 1581 de 2012).

Las columnas del esquema marcadas con `seudonimizar: true` se reemplazan,
apenas se leen las fuentes, por un seudónimo HMAC-SHA256 (64 caracteres hex):

    seudonimo = HMAC-SHA256(clave_secreta, valor.strip())

- Es idempotente: un valor que ya es un seudónimo (64 caracteres hex en minúsculas)
  no se vuelve a seudonimizar; así se puede reprocesar desde Bronze.
- Es determinista: el mismo valor produce siempre el mismo seudónimo, así que
  la clave de negocio, los duplicados y los cruces entre tablas siguen funcionando.
- No es reversible sin la clave: no se puede recuperar el valor original a partir
  del seudónimo. Sin la clave tampoco se pueden recalcular seudónimos por fuerza
  bruta (a diferencia de un hash SHA-256 simple).
- La clave se lee de una variable de entorno (por defecto ETL_SEUDONIMIZACION_SECRET),
  nunca del YAML. Si se pierde o se cambia, los datos nuevos tendrán seudónimos
  distintos a los ya cargados: guárdela en un gestor de secretos.

Conversión única de los datos ya cargados (como administrador, con respaldo previo):

    python -m src.seudonimizacion --convertir
"""

import argparse
import hashlib
import hmac
import logging
import os
import re

import pandas as pd

from src.configuracion import CONFIG

logger = logging.getLogger(__name__)

VARIABLE_CLAVE_POR_DEFECTO = "ETL_SEUDONIMIZACION_SECRET"
LONGITUD_MINIMA_CLAVE = 32
LONGITUD_SEUDONIMO = 64
PATRON_SEUDONIMO = re.compile(r"^[0-9a-f]{64}$")


# ---------------------------------------------------------------
# Clave
# ---------------------------------------------------------------

def variable_clave(config: dict = CONFIG) -> str:
    seccion = config.get("seudonimizacion") or {}
    return seccion.get("clave_env", VARIABLE_CLAVE_POR_DEFECTO)


def obtener_clave(config: dict = CONFIG) -> bytes:
    """Clave secreta desde el entorno. Falla si no existe o es demasiado corta."""

    nombre = variable_clave(config)
    clave = os.getenv(nombre, "")

    if not clave:
        raise ValueError(
            f"El esquema tiene columnas con 'seudonimizar: true' pero la variable de "
            f"entorno {nombre} no está definida. Defínala en .env (local) o como "
            f"Variable de Airflow."
        )

    if len(clave) < LONGITUD_MINIMA_CLAVE:
        raise ValueError(
            f"La clave de {nombre} debe tener al menos {LONGITUD_MINIMA_CLAVE} caracteres."
        )

    return clave.encode("utf-8")


# ---------------------------------------------------------------
# Seudonimización
# ---------------------------------------------------------------

def es_seudonimo(valor) -> bool:
    return isinstance(valor, str) and PATRON_SEUDONIMO.match(valor) is not None


def seudonimizar_valor(valor, clave: bytes):
    """HMAC-SHA256 del valor normalizado. Los vacíos se mantienen vacíos."""

    if valor is None or (not isinstance(valor, str) and pd.isna(valor)):
        return valor

    texto = str(valor).strip()

    if not texto:
        return valor

    # Ya es un seudónimo (p. ej. un reproceso desde Bronze): no se vuelve a aplicar
    if es_seudonimo(texto):
        return texto

    return hmac.new(clave, texto.encode("utf-8"), hashlib.sha256).hexdigest()


def seudonimizar_dataframe(df: pd.DataFrame, columnas: list[str], clave: bytes) -> pd.DataFrame:
    """Copia de df con las columnas indicadas seudonimizadas."""

    if not columnas or df.empty:
        return df

    resultado = df.copy()

    for columna in columnas:
        if columna in resultado.columns:
            resultado[columna] = resultado[columna].map(
                lambda valor: seudonimizar_valor(valor, clave)
            ).astype(resultado[columna].dtype)

    logger.info("Columnas seudonimizadas: %s", ", ".join(columnas))
    return resultado


# ---------------------------------------------------------------
# Conversión única de los datos existentes
# ---------------------------------------------------------------

def convertir_existentes(engine, config: dict = CONFIG) -> dict:
    """
    Seudonimiza, en una sola transacción, los valores en claro que ya están en la
    tabla destino y en el historial de rechazos. Es idempotente: los valores que
    ya son seudónimos no se tocan.
    """

    from sqlalchemy import text

    from src.esquema import obtener_esquema
    from src.sql_utils import validar_identificador

    columnas = obtener_esquema(config).seudonimizadas

    if not columnas:
        raise ValueError("El esquema no tiene columnas con 'seudonimizar: true'.")

    clave = obtener_clave(config)
    base = config["base_datos"]
    esquema_db = validar_identificador(base.get("esquema", "public"), "esquema")
    destino = f"{esquema_db}.{validar_identificador(base['tabla_destino'], 'tabla_destino')}"
    tabla_rechazos = base.get("tabla_rechazos")
    rechazos = (
        f"{esquema_db}.{validar_identificador(tabla_rechazos, 'tabla_rechazos')}"
        if tabla_rechazos else None
    )

    resumen = {}

    with engine.begin() as conexion:
        for columna in columnas:
            validar_identificador(columna, "columna")

            valores = {
                fila[0]
                for fila in conexion.execute(text(
                    f"SELECT DISTINCT {columna} FROM {destino} "
                    f"WHERE {columna} IS NOT NULL AND {columna} !~ '^[0-9a-f]{{64}}$'"
                ))
            }

            if rechazos:
                valores |= {
                    fila[0]
                    for fila in conexion.execute(
                        text(
                            f"SELECT DISTINCT registro->>:columna FROM {rechazos} "
                            f"WHERE registro ? :columna AND registro->>:columna IS NOT NULL "
                            f"AND registro->>:columna !~ '^[0-9a-f]{{64}}$'"
                        ),
                        {"columna": columna},
                    )
                }

            pares = [
                {"original": valor, "seudonimo": seudonimizar_valor(valor, clave)}
                for valor in valores
                if str(valor).strip()
            ]

            filas_destino = filas_rechazos = 0

            for par in pares:
                filas_destino += conexion.execute(
                    text(
                        f"UPDATE {destino} SET {columna} = :seudonimo "
                        f"WHERE {columna} = :original"
                    ),
                    par,
                ).rowcount

                if rechazos:
                    filas_rechazos += conexion.execute(
                        text(
                            f"UPDATE {rechazos} SET registro = jsonb_set("
                            f"registro, ARRAY[:columna], to_jsonb(CAST(:seudonimo AS text))) "
                            f"WHERE registro->>:columna = :original"
                        ),
                        {**par, "columna": columna},
                    ).rowcount

            resumen[columna] = {
                "valores": len(pares),
                "filas_destino": filas_destino,
                "filas_rechazos": filas_rechazos,
            }
            logger.info(
                "Columna %s: %s valores distintos | %s filas en %s | %s filas en %s",
                columna, len(pares), filas_destino, destino, filas_rechazos, rechazos,
            )

    return resumen


def main(argumentos: list[str] | None = None) -> int:
    from src.registro_logs import configurar_logging

    parser = argparse.ArgumentParser(description="Seudonimización de datos personales.")
    parser.add_argument(
        "--convertir",
        action="store_true",
        help="Seudonimiza los datos ya cargados (conversión única, no reversible).",
    )
    args = parser.parse_args(argumentos)

    configurar_logging()

    if not args.convertir:
        parser.print_help()
        return 0

    try:
        from src.conexion_db import obtener_engine

        resumen = convertir_existentes(obtener_engine())
        logger.info("Conversión terminada: %s", resumen)
        logger.info(
            "Reconstruya la capa Gold completa: python -m src.transformar --full-refresh"
        )
        return 0
    except Exception:
        logger.exception("La conversión falló; no se modificó ningún dato")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
