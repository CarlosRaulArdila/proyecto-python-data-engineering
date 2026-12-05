"""
Catálogos de valores: unifica las distintas escrituras de un mismo valor
(mayúsculas, tildes, espacios, guiones) en su forma correcta.

Configuración (config.yaml):

    catalogos:
      cirujanos:
        aprender: true          # un valor nuevo se guarda como se escribió la primera vez
        primera_por: "fecha"    # "primera vez" = la fecha más antigua (opcional)
        valores:                # escrituras correctas
          - "María Jesús Puy"
          - "Alex García-Faura"
        sinonimos:              # variantes que no se resuelven solo con tildes/mayúsculas
          "Guilio Timillero": "Giulio Timillero"

    esquema:
      columnas:
        - nombre: "cirujano"
          tipo: "texto"
          catalogo: "cirujanos"

"MARIA JESUS PUY", "maría jesús puy" y " Maria  Jesus Puy" tienen la misma clave
("maria jesus puy") y quedan como "María Jesús Puy".

El catálogo vive en <esquema>.etl_catalogo_valores (clave -> valor) y se puede
corregir sin publicar versiones:

    -- Unir una variante con errores de escritura a su forma correcta
    UPDATE anestesia.etl_catalogo_valores
       SET valor = 'Giulio Timillero', origen = 'manual'
     WHERE catalogo = 'cirujanos' AND clave = 'guilio timillero';

En cada ejecución, la etapa:
  1. carga en la tabla los valores y sinónimos de config.yaml (lo 'manual' manda);
  2. aprende los valores nuevos (con una sugerencia si se parecen a uno conocido);
  3. corrige el lote actual (archivo de datos limpios);
  4. corrige también lo ya cargado en la tabla destino (Silver), de modo que una
     corrección hecha hoy se aplica a todo el histórico.
"""

import difflib
import logging
import re
import unicodedata

import pandas as pd
from sqlalchemy import text

from src.configuracion import CONFIG, resolver_ruta
from src.esquema import obtener_esquema
from src.sql_utils import nombre_tabla

logger = logging.getLogger(__name__)

TABLA = "etl_catalogo_valores"
CLAVES_CATALOGO = {"valores", "sinonimos", "aprender", "primera_por"}
SIMILITUD_MINIMA = 0.85


# ---------------------------------------------------------------
# Funciones puras
# ---------------------------------------------------------------

def limpiar_valor(valor) -> str:
    """Quita espacios al inicio, al final y repetidos."""
    return re.sub(r"\s+", " ", str(valor)).strip()


def clave(valor) -> str:
    """'  Álex GARCÍA-faura ' -> 'alex garcia faura' (sin tildes, mayúsculas ni signos)."""
    sin_tildes = unicodedata.normalize("NFKD", str(valor)).encode("ascii", "ignore").decode()
    return re.sub(r"[^0-9a-z]+", " ", sin_tildes.casefold()).strip()


def parecido(clave_nueva: str, conocidos: dict[str, str]) -> str | None:
    """
    Valor conocido más parecido a una clave nueva (o None): errores de escritura
    ('guilio timillero' ~ 'giulio timillero') o abreviaturas ('m benigna' ~
    'michaela benigna', 'moragon' ~ 'marta moragon').
    """

    mejor, puntaje = None, 0.0
    palabras = clave_nueva.split()

    for clave_conocida, valor in conocidos.items():
        r = difflib.SequenceMatcher(None, clave_nueva, clave_conocida).ratio()
        otras = clave_conocida.split()
        # Todas las palabras nuevas son palabras (o iniciales) del conocido
        abreviado = bool(palabras) and len(palabras) <= len(otras) and all(
            any(o == p or (len(p) == 1 and o.startswith(p)) for o in otras) for p in palabras
        )
        if abreviado and any(len(p) > 2 for p in palabras):
            r = max(r, 0.9)
        if r > puntaje:
            mejor, puntaje = valor, r

    return mejor if puntaje >= SIMILITUD_MINIMA else None


def validar_config_catalogos(config: dict) -> dict:
    """Valida la sección `catalogos` y las columnas que la usan. Devuelve {catalogo: config}."""

    catalogos = config.get("catalogos") or {}
    if not isinstance(catalogos, dict):
        raise ValueError("'catalogos' debe ser un diccionario {nombre: configuración}.")

    for nombre, seccion in catalogos.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,59}", str(nombre)):
            raise ValueError(f"Nombre de catálogo inválido: {nombre!r}")
        seccion = seccion or {}
        desconocidas = set(seccion) - CLAVES_CATALOGO
        if desconocidas:
            raise ValueError(f"catalogos.{nombre}: claves desconocidas {sorted(desconocidas)}")
        valores = seccion.get("valores") or []
        sinonimos = seccion.get("sinonimos") or {}
        if not isinstance(valores, list) or not all(isinstance(v, str) for v in valores):
            raise ValueError(f"catalogos.{nombre}.valores debe ser una lista de textos.")
        if not isinstance(sinonimos, dict):
            raise ValueError(f"catalogos.{nombre}.sinonimos debe ser {{variante: valor correcto}}.")

        vistos: dict[str, str] = {}
        for valor in valores:
            k = clave(valor)
            if not k:
                raise ValueError(f"catalogos.{nombre}: hay un valor vacío en la lista.")
            if k in vistos and vistos[k] != limpiar_valor(valor):
                raise ValueError(
                    f"catalogos.{nombre}: '{vistos[k]}' y '{limpiar_valor(valor)}' son el "
                    "mismo valor escrito de dos formas; deje solo la correcta."
                )
            vistos[k] = limpiar_valor(valor)

    for columna in obtener_esquema(config).columnas:
        if columna.catalogo and columna.catalogo not in catalogos:
            raise ValueError(
                f"La columna '{columna.nombre}' usa el catálogo '{columna.catalogo}', "
                "que no está definido en 'catalogos'."
            )

    return catalogos


def entradas_de_configuracion(nombre: str, seccion: dict) -> dict[str, str]:
    """{clave: valor correcto} de la lista y los sinónimos de un catálogo."""

    entradas = {clave(v): limpiar_valor(v) for v in seccion.get("valores") or []}
    for variante, correcto in (seccion.get("sinonimos") or {}).items():
        entradas[clave(variante)] = limpiar_valor(correcto)
    return entradas


def aprender(
    candidatos: list[tuple[str, object]], mapa: dict[str, str]
) -> dict[str, tuple[str, str | None]]:
    """
    Valores nuevos a partir de (valor escrito, fecha) en orden de aparición:
    {clave: (valor como se escribió la primera vez, sugerencia)}. "Primera vez"
    es la fecha más antigua; sin fecha, el primero que aparece.
    """

    primeros: dict[str, tuple[object, int, str]] = {}
    for orden, (valor, fecha) in enumerate(candidatos):
        if valor is None or (isinstance(valor, float) and pd.isna(valor)):
            continue
        limpio = limpiar_valor(valor)
        k = clave(limpio)
        if not k or k in mapa:
            continue
        criterio = (pd.Timestamp(fecha) if fecha is not None and not pd.isna(fecha)
                    else pd.Timestamp.max)
        if k not in primeros or (criterio, orden) < primeros[k][:2]:
            primeros[k] = (criterio, orden, limpio)

    return {k: (limpio, parecido(k, mapa)) for k, (_, _, limpio) in primeros.items()}


def aplicar(serie: pd.Series, mapa: dict[str, str]) -> pd.Series:
    """Reemplaza cada valor por su forma correcta (los vacíos no se tocan)."""

    def corregir(valor):
        if valor is None or (isinstance(valor, float) and pd.isna(valor)):
            return valor
        limpio = limpiar_valor(valor)
        return mapa.get(clave(limpio), limpio) if limpio else valor

    return serie.map(corregir)


# ---------------------------------------------------------------
# Etapa del pipeline
# ---------------------------------------------------------------

def _leer_mapa(conexion, tabla: str) -> dict[str, dict[str, str]]:
    mapa: dict[str, dict[str, str]] = {}
    for fila in conexion.execute(text(f"SELECT catalogo, clave, valor FROM {tabla}")):
        mapa.setdefault(fila.catalogo, {})[fila.clave] = fila.valor
    return mapa


def normalizar_catalogos(contexto: dict | None = None, config: dict = CONFIG) -> dict:
    """Etapa del pipeline (entre limpiar y validar)."""

    from src.conexion_db import obtener_engine

    catalogos = validar_config_catalogos(config)
    esquema = obtener_esquema(config)
    columnas = [c for c in esquema.columnas if c.catalogo]
    if not columnas:
        logger.info("No hay columnas con catálogo.")
        return {}

    bd = config["base_datos"]
    tabla_catalogo = nombre_tabla(bd["esquema"], TABLA)
    tabla_destino = nombre_tabla(bd["esquema"], bd["tabla_destino"])
    actualizacion = bd.get("columna_actualizacion")
    clave_negocio = set(config["pipeline"].get("clave_negocio") or [])

    archivo = resolver_ruta(config["rutas"]["processed"]) / config["archivos"]["limpios"]
    lote = (
        pd.read_csv(archivo, dtype=str, keep_default_na=False, na_values=[""], encoding="utf-8-sig")
        if archivo.exists() else pd.DataFrame()
    )

    aprendidos = corregidos_lote = corregidos_silver = 0

    with obtener_engine().begin() as conexion:
        # 1. Lista y sinónimos de config.yaml (una corrección manual no se pisa)
        for nombre, seccion in catalogos.items():
            for k, valor in entradas_de_configuracion(nombre, seccion or {}).items():
                conexion.execute(text(
                    f"INSERT INTO {tabla_catalogo} (catalogo, clave, valor, origen) "
                    "VALUES (:c, :k, :v, 'configuracion') "
                    "ON CONFLICT (catalogo, clave) DO UPDATE "
                    "SET valor = EXCLUDED.valor, origen = 'configuracion', "
                    "    sugerencia = NULL, fecha_actualizacion = now() "
                    f"WHERE {tabla_catalogo}.origen <> 'manual' "
                    f"  AND ({tabla_catalogo}.valor <> EXCLUDED.valor "
                    f"       OR {tabla_catalogo}.origen <> 'configuracion')"
                ), {"c": nombre, "k": k, "v": valor})

        mapa = _leer_mapa(conexion, tabla_catalogo)

        for columna in columnas:
            nombre = columna.catalogo
            seccion = catalogos[nombre] or {}
            conocidos = mapa.setdefault(nombre, {})
            por_fecha = seccion.get("primera_por")
            col = columna.nombre

            # 2. Aprender: valores del lote y de lo ya cargado, en orden de fecha
            if seccion.get("aprender", True):
                candidatos = []
                if col in lote.columns:
                    fechas = (
                        esquema.columna(por_fecha).a_fecha(lote[por_fecha])
                        if por_fecha and por_fecha in lote.columns else [None] * len(lote)
                    )
                    candidatos += list(zip(lote[col], fechas, strict=True))
                orden = f"min({por_fecha})" if por_fecha else "NULL"
                candidatos += [
                    (fila[0], fila[1]) for fila in conexion.execute(text(
                        f"SELECT {col}, {orden} FROM {tabla_destino} "
                        f"WHERE {col} IS NOT NULL GROUP BY {col}"
                    ))
                ]
                for k, (valor, sugerencia) in aprender(candidatos, conocidos).items():
                    conexion.execute(text(
                        f"INSERT INTO {tabla_catalogo} "
                        "(catalogo, clave, valor, origen, sugerencia) "
                        "VALUES (:c, :k, :v, 'aprendido', :s) ON CONFLICT DO NOTHING"
                    ), {"c": nombre, "k": k, "v": valor, "s": sugerencia})
                    conocidos[k] = valor
                    aprendidos += 1
                    pista = (
                        f" (¿es '{sugerencia}'? revise vw_etl_catalogo_revision)"
                        if sugerencia else ""
                    )
                    logger.info("Catálogo %s: valor nuevo '%s'%s", nombre, valor, pista)

            # 3. Lote actual
            if col in lote.columns:
                corregido = aplicar(lote[col], conocidos)
                corregidos_lote += int((corregido.fillna("") != lote[col].fillna("")).sum())
                lote[col] = corregido

            # 4. Histórico ya cargado (no se toca una columna de la clave de negocio)
            if col in clave_negocio:
                logger.warning(
                    "'%s' es parte de la clave de negocio: no se corrige en Silver.", col
                )
                continue
            marca = f", {actualizacion} = now()" if actualizacion else ""
            actuales = [fila[0] for fila in conexion.execute(text(
                f"SELECT DISTINCT {col} FROM {tabla_destino} WHERE {col} IS NOT NULL"
            ))]
            for actual in actuales:
                correcto = conocidos.get(clave(actual), limpiar_valor(actual))
                if correcto != actual:
                    resultado = conexion.execute(text(
                        f"UPDATE {tabla_destino} SET {col} = :nuevo{marca} WHERE {col} = :viejo"
                    ), {"nuevo": correcto, "viejo": actual})
                    corregidos_silver += resultado.rowcount

    if not lote.empty:
        lote.to_csv(archivo, index=False, encoding="utf-8-sig")

    logger.info(
        "Catálogos | valores nuevos: %s | corregidos en el lote: %s | corregidos en %s: %s",
        aprendidos, corregidos_lote, tabla_destino, corregidos_silver,
    )
    return {
        "valores_nuevos_catalogo": aprendidos,
        "valores_corregidos": corregidos_lote + corregidos_silver,
    }
