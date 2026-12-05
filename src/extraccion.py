"""
Extracción de fuentes remotas (primera etapa del pipeline).

Descarga cada fuente `google_sheets` y `sharepoint` a la carpeta de aterrizaje
(rutas.aterrizaje, por defecto data/aterrizaje/<pipeline_id>) con un nombre fijo
por fuente. Desde ahí el resto del pipeline la trata como un archivo local: si el
contenido no cambió, la huella SHA-256 es la misma y la ingesta incremental la omite.

Credenciales, solo en el entorno (.env local o Variables de Airflow):

    Google Sheets   ETL_GOOGLE_SECRET_JSON (contenido del JSON de la cuenta de
                    servicio) o GOOGLE_APPLICATION_CREDENTIALS (ruta al JSON).
                    Comparta cada hoja con el correo de la cuenta de servicio
                    (solo lectura).
    SharePoint      ETL_SHAREPOINT_TENANT_ID, ETL_SHAREPOINT_CLIENT_ID y
                    ETL_SHAREPOINT_CLIENT_SECRET de un registro de aplicación de
                    Microsoft Entra con el permiso Sites.Selected (lectura solo en
                    los sitios autorizados).

Si una descarga falla, la etapa falla: el pipeline no carga datos viejos creyendo
que son nuevos. Uso manual:

    python -m src.extraccion
"""

import csv
import io
import json
import logging
import os
import time
from pathlib import Path
from urllib.parse import quote

import requests

from src.configuracion import CONFIG, resolver_ruta
from src.fuentes import es_remota, nombre_aterrizaje, tipo_de, validar_fuente

logger = logging.getLogger(__name__)

TIEMPO_MAXIMO = (10, 120)  # conexión, lectura (segundos)
INTENTOS = 4
REINTENTABLES = {429, 500, 502, 503, 504}

ALCANCE_SHEETS = "https://www.googleapis.com/auth/spreadsheets.readonly"
API_SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
API_GRAPH = "https://graph.microsoft.com/v1.0"


class ErrorDeExtraccion(RuntimeError):
    """Una fuente remota no se pudo descargar."""


# ---------------------------------------------------------------
# HTTP con reintentos
# ---------------------------------------------------------------

def solicitar(metodo: str, url: str, **opciones) -> requests.Response:
    """Petición con reintentos ante límites de cuota (429) y errores temporales (5xx)."""

    for intento in range(1, INTENTOS + 1):
        try:
            respuesta = requests.request(metodo, url, timeout=TIEMPO_MAXIMO, **opciones)
        except requests.RequestException as error:
            if intento == INTENTOS:
                raise ErrorDeExtraccion(f"Sin conexión con {url.split('?')[0]}: {error}") from error
            time.sleep(2 ** intento)
            continue

        if respuesta.status_code in REINTENTABLES and intento < INTENTOS:
            espera = int(respuesta.headers.get("Retry-After", 2 ** intento))
            logger.warning("HTTP %s en %s; reintento en %s s", respuesta.status_code, url, espera)
            time.sleep(min(espera, 60))
            continue

        if respuesta.status_code >= 400:
            detalle = respuesta.text[:300].replace("\n", " ")
            raise ErrorDeExtraccion(
                f"HTTP {respuesta.status_code} en {url.split('?')[0]}: {detalle}"
            )

        return respuesta

    raise ErrorDeExtraccion(f"No se pudo completar la solicitud a {url}")  # pragma: no cover


# ---------------------------------------------------------------
# Google Sheets
# ---------------------------------------------------------------

def credenciales_google() -> dict:
    contenido = os.getenv("ETL_GOOGLE_SECRET_JSON", "").strip()

    if contenido:
        return json.loads(contenido)

    ruta = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()

    if ruta and Path(ruta).is_file():
        return json.loads(Path(ruta).read_text(encoding="utf-8"))

    raise ErrorDeExtraccion(
        "Fuente de Google Sheets sin credenciales: defina ETL_GOOGLE_SECRET_JSON "
        "(contenido del JSON de la cuenta de servicio) o GOOGLE_APPLICATION_CREDENTIALS."
    )


def token_google() -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    credenciales = service_account.Credentials.from_service_account_info(
        credenciales_google(), scopes=[ALCANCE_SHEETS]
    )
    credenciales.refresh(Request())
    return credenciales.token


def columnas_excluidas(encabezados: list, patrones: list[str]) -> set[int]:
    """Posiciones de los encabezados que coinciden con algún patrón (sin tildes; admite *)."""

    from fnmatch import fnmatchcase

    from src.esquema import normalizar_encabezado

    normalizados = [normalizar_encabezado(p) for p in patrones]
    return {
        i for i, encabezado in enumerate(encabezados)
        if any(fnmatchcase(normalizar_encabezado(encabezado), p) for p in normalizados)
    }


def descargar_google_sheets(fuente: dict, destino: Path, token: str) -> int:
    """Escribe la pestaña como CSV (primera fila = encabezados). Devuelve las filas de datos."""

    cabecera = {"Authorization": f"Bearer {token}"}
    hoja_id = quote(fuente["hoja_id"], safe="")
    pestana = fuente.get("pestana")

    if not pestana:
        metadatos = solicitar(
            "GET", f"{API_SHEETS}/{hoja_id}", headers=cabecera,
            params={"fields": "sheets.properties.title"},
        ).json()
        pestana = metadatos["sheets"][0]["properties"]["title"]

    valores = solicitar(
        "GET",
        f"{API_SHEETS}/{hoja_id}/values/{quote(pestana, safe='')}",
        headers=cabecera,
        params={"valueRenderOption": "FORMATTED_VALUE", "majorDimension": "ROWS"},
    ).json().get("values", [])

    if not valores:
        raise ErrorDeExtraccion(f"La pestaña '{pestana}' de '{fuente['nombre']}' está vacía.")

    ancho = len(valores[0])
    # La API omite las celdas vacías al final de cada fila: se completan
    filas = [fila[:ancho] + [""] * (ancho - len(fila)) for fila in valores]

    # Datos personales que el pipeline no necesita: no llegan nunca al disco
    excluidas = columnas_excluidas(filas[0], fuente.get("excluir_columnas") or [])
    if excluidas:
        filas = [[c for i, c in enumerate(fila) if i not in excluidas] for fila in filas]
        logger.info(
            "%s: %s columnas excluidas en la descarga (excluir_columnas).",
            fuente["nombre"], len(excluidas),
        )

    salida = io.StringIO()
    escritor = csv.writer(salida, lineterminator="\n")
    escritor.writerows(filas)

    escribir_atomico(destino, salida.getvalue().encode("utf-8"))
    return len(valores) - 1


# ---------------------------------------------------------------
# SharePoint (Microsoft Graph)
# ---------------------------------------------------------------

def token_microsoft() -> str:
    variables = (
        "ETL_SHAREPOINT_TENANT_ID", "ETL_SHAREPOINT_CLIENT_ID", "ETL_SHAREPOINT_CLIENT_SECRET"
    )
    tenant, cliente, secreto = (os.getenv(v, "").strip() for v in variables)

    if not (tenant and cliente and secreto):
        raise ErrorDeExtraccion(
            "Fuente de SharePoint sin credenciales: defina " + ", ".join(variables) + "."
        )

    respuesta = solicitar(
        "POST",
        f"https://login.microsoftonline.com/{quote(tenant, safe='')}/oauth2/v2.0/token",
        data={
            "grant_type": "client_credentials",
            "client_id": cliente,
            "client_secret": secreto,
            "scope": "https://graph.microsoft.com/.default",
        },
    )
    return respuesta.json()["access_token"]


def descargar_sharepoint(fuente: dict, destino: Path, token: str) -> int:
    """Descarga el archivo tal cual (Excel o CSV). Devuelve su tamaño en bytes."""

    cabecera = {"Authorization": f"Bearer {token}"}
    host, _, ruta_sitio = fuente["sitio"].removeprefix("https://").partition("/")

    sitio = solicitar(
        "GET", f"{API_GRAPH}/sites/{host}:/{ruta_sitio.strip('/')}", headers=cabecera
    ).json()

    biblioteca = fuente.get("biblioteca")

    if biblioteca:
        unidades = solicitar(
            "GET", f"{API_GRAPH}/sites/{sitio['id']}/drives", headers=cabecera
        ).json().get("value", [])
        unidad = next((u for u in unidades if u.get("name") == biblioteca), None)

        if unidad is None:
            nombres = ", ".join(u.get("name", "?") for u in unidades)
            raise ErrorDeExtraccion(
                f"No existe la biblioteca '{biblioteca}' en {fuente['sitio']}. "
                f"Disponibles: {nombres}"
            )
        base = f"{API_GRAPH}/drives/{unidad['id']}"
    else:
        base = f"{API_GRAPH}/sites/{sitio['id']}/drive"

    ruta = quote(fuente["ruta"].strip("/"))
    contenido = solicitar(
        "GET", f"{base}/root:/{ruta}:/content", headers=cabecera, allow_redirects=True
    ).content

    escribir_atomico(destino, contenido)
    return len(contenido)


# ---------------------------------------------------------------
# Etapa
# ---------------------------------------------------------------

def escribir_atomico(destino: Path, contenido: bytes) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_name(destino.name + ".tmp")
    temporal.write_bytes(contenido)
    os.replace(temporal, destino)


def carpeta_aterrizaje(config: dict = CONFIG) -> Path:
    ruta = config.get("rutas", {}).get("aterrizaje")

    if ruta:
        return resolver_ruta(ruta)

    pipeline_id = config.get("pipeline", {}).get("id", "pipeline_principal")
    return resolver_ruta("data/aterrizaje") / pipeline_id


def extraer_fuentes(contexto: dict | None = None, config: dict = CONFIG) -> dict:
    """Etapa del pipeline: descarga las fuentes remotas a la carpeta de aterrizaje."""

    remotas = [f for f in config["fuentes"] if es_remota(f)]

    if not remotas:
        logger.info("No hay fuentes remotas que descargar.")
        return {}

    for fuente in remotas:
        validar_fuente(fuente)

    carpeta = carpeta_aterrizaje(config)
    tokens: dict[str, str] = {}

    for fuente in remotas:
        tipo = tipo_de(fuente)
        destino = carpeta / nombre_aterrizaje(fuente)

        if tipo not in tokens:
            tokens[tipo] = token_google() if tipo == "google_sheets" else token_microsoft()

        if tipo == "google_sheets":
            filas = descargar_google_sheets(fuente, destino, tokens[tipo])
            logger.info("Google Sheets | %s: %s filas -> %s", fuente["nombre"], filas, destino)
        else:
            tamano = descargar_sharepoint(fuente, destino, tokens[tipo])
            logger.info("SharePoint | %s: %s bytes -> %s", fuente["nombre"], tamano, destino)

    return {"fuentes_extraidas": len(remotas)}


def main() -> int:
    from src.registro_logs import configurar_logging

    configurar_logging()

    try:
        import src.conexion_db  # noqa: F401  (carga .env)

        extraer_fuentes()
        return 0
    except Exception:
        logger.exception("La extracción falló")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
