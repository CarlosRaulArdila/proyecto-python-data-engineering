"""
Frescura de las fuentes: detecta cuando una fuente deja de enviar datos nuevos.

Las alertas de fallo no cubren este caso: si un hospital deja de enviar su CSV
(o envía siempre el mismo), el pipeline termina EXITOSO sin datos nuevos. Esta
etapa mide, por fuente, cuánto hace que llegó un archivo con contenido NUEVO
(una huella SHA-256 que no se había visto) y lo compara con un umbral:

    frescura:
      max_horas: 48            # por defecto para todas las fuentes
      accion: "advertir"       # advertir (alerta ADVERTENCIA) | fallar
      por_fuente:              # opcional: umbrales distintos
        "Hospital 3": 168
        "Histórico 2023": false  # fuente cerrada (no recibe datos nuevos): no se vigila

- advertir: la ejecución termina EXITOSO con advertencia, que llega por los
  canales de alerta configurados (estado ADVERTENCIA).
- fallar: la ejecución termina FALLIDO (la carga ya se hizo; solo marca el fallo).

Va como última etapa, después de registrar_ingesta, para contar los archivos de
la propia ejecución. Solo lee etl_archivos_procesados: no necesita permisos nuevos.

Consulta manual:
    python -m src.frescura
"""

import logging
from datetime import UTC, datetime

from sqlalchemy import text

from src.configuracion import CONFIG

logger = logging.getLogger(__name__)

ACCIONES = {"advertir", "fallar"}


class FuenteDesactualizada(RuntimeError):
    """Una o más fuentes superaron su umbral de frescura (accion: fallar)."""


def validar_config_frescura(seccion: dict | None) -> dict | None:
    if not seccion:
        return None

    max_horas = seccion.get("max_horas")
    if not isinstance(max_horas, (int, float)) or max_horas <= 0:
        raise ValueError("frescura.max_horas debe ser un número mayor que 0.")

    accion = seccion.get("accion", "advertir")
    if accion not in ACCIONES:
        raise ValueError(f"frescura.accion inválida: {accion!r}. Use {sorted(ACCIONES)}.")

    por_fuente = seccion.get("por_fuente") or {}
    for fuente, horas in por_fuente.items():
        if horas is False:
            continue  # fuente histórica: no se vigila
        if isinstance(horas, bool) or not isinstance(horas, (int, float)) or horas <= 0:
            raise ValueError(
                f"frescura.por_fuente[{fuente!r}] debe ser mayor que 0 (o false para no vigilarla)."
            )

    return {"max_horas": max_horas, "accion": accion, "por_fuente": por_fuente}


def tabla_archivos(config: dict = CONFIG) -> str:
    from src.sql_utils import validar_identificador

    base = config.get("base_datos", {})
    esquema = validar_identificador(base.get("esquema", "public"), "esquema")
    tabla = validar_identificador(
        base.get("tabla_archivos", "etl_archivos_procesados"), "tabla_archivos"
    )
    return f"{esquema}.{tabla}"


def ultimos_datos_nuevos(conexion, tabla: str, pipeline_id: str) -> dict[str, datetime]:
    """Por fuente: cuándo llegó por primera vez el archivo nuevo más reciente."""

    filas = conexion.execute(
        text(f"""
            SELECT fuente, max(primera_vez) AS ultimo_nuevo
            FROM (
                SELECT fuente, hash_sha256, min(fecha_registro) AS primera_vez
                FROM {tabla}
                WHERE pipeline_id = :pipeline_id
                GROUP BY fuente, hash_sha256
            ) AS archivos
            GROUP BY fuente
        """),
        {"pipeline_id": pipeline_id},
    )
    return {fila.fuente: fila.ultimo_nuevo for fila in filas}


def evaluar(
    fuentes: list[str],
    ultimos: dict[str, datetime],
    seccion: dict,
    ahora: datetime | None = None,
) -> list[dict]:
    """Estado de cada fuente configurada: horas sin datos nuevos y si incumple."""

    ahora = ahora or datetime.now(UTC)
    estados = []

    for fuente in fuentes:
        umbral = seccion["por_fuente"].get(fuente, seccion["max_horas"])
        if umbral is False:
            continue
        ultimo = ultimos.get(fuente)
        horas = None if ultimo is None else (ahora - ultimo).total_seconds() / 3600

        estados.append({
            "fuente": fuente,
            "ultimo_dato_nuevo": ultimo,
            "horas_sin_datos_nuevos": horas,
            "umbral_horas": umbral,
            "desactualizada": horas is None or horas > umbral,
        })

    return estados


def describir(estado: dict) -> str:
    if estado["ultimo_dato_nuevo"] is None:
        return f"{estado['fuente']}: nunca ha enviado datos"

    return (
        f"{estado['fuente']}: {estado['horas_sin_datos_nuevos']:.0f} h sin datos nuevos "
        f"(máximo {estado['umbral_horas']:g} h)"
    )


def estado_frescura(config: dict = CONFIG, engine=None) -> list[dict]:
    seccion = validar_config_frescura(config.get("frescura"))

    if seccion is None:
        return []

    if engine is None:
        from src.conexion_db import obtener_engine

        engine = obtener_engine()

    pipeline_id = config["pipeline"].get("id", "pipeline_principal")
    fuentes = [fuente["nombre"] for fuente in config["fuentes"]]

    with engine.connect() as conexion:
        ultimos = ultimos_datos_nuevos(conexion, tabla_archivos(config), pipeline_id)

    return evaluar(fuentes, ultimos, seccion)


def evaluar_frescura(contexto: dict | None = None) -> dict:
    """Etapa del pipeline (última): advierte o falla si una fuente está desactualizada."""

    contexto = contexto or {}
    seccion = validar_config_frescura(CONFIG.get("frescura"))

    if seccion is None:
        logger.info("No hay umbrales de frescura configurados.")
        return {}

    estados = estado_frescura(CONFIG)
    desactualizadas = [e for e in estados if e["desactualizada"]]

    for estado in estados:
        logger.info("Frescura | %s", describir(estado))

    if not desactualizadas:
        logger.info("Todas las fuentes enviaron datos nuevos dentro de su umbral.")
        return {"fuentes_desactualizadas": 0}

    mensaje = "Fuentes sin datos nuevos: " + "; ".join(describir(e) for e in desactualizadas)

    if seccion["accion"] == "fallar":
        raise FuenteDesactualizada(mensaje)

    logger.warning(mensaje)
    contexto.setdefault("advertencias", []).append(mensaje)

    return {"fuentes_desactualizadas": len(desactualizadas)}


def main() -> int:
    from src.registro_logs import configurar_logging

    configurar_logging()

    try:
        estados = estado_frescura()
    except Exception:
        logger.exception("No se pudo consultar la frescura")
        return 1

    if not estados:
        logger.info("El pipeline no tiene sección 'frescura'.")
        return 0

    for estado in estados:
        marca = "DESACTUALIZADA" if estado["desactualizada"] else "al día"
        logger.info("%-15s %s", marca, describir(estado))

    return 1 if any(e["desactualizada"] for e in estados) else 0


if __name__ == "__main__":
    raise SystemExit(main())
