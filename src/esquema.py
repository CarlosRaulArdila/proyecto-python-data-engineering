"""
Esquema (contrato de datos) declarado en config.yaml.

Define, en un solo lugar, las columnas que maneja el pipeline, su tipo
y si son obligatorias. Los módulos del motor lo usan para leer, limpiar
y cargar los datos sin tener nombres de columnas escritos en el código.

Ejemplo en config.yaml:

    esquema:
      columnas:
        - nombre: "numero_historia"
          tipo: "texto"
          etiqueta: "Número de historia"   # usado en los mensajes
          longitud_max: 20
        - nombre: "edad"
          tipo: "entero"
        - nombre: "hospital_origen"
          tipo: "texto"
          derivada: true      # la añade el pipeline, no viene en la fuente

Tipos admitidos: texto, entero, decimal, fecha, booleano.

Fuentes con encabezados distintos (p. ej. un año con otra plantilla):

        - nombre: "clinica"
          tipo: "texto"
          alias: ["Clínica", "Centro"]     # encabezados posibles en el origen
        - nombre: "fecha"
          tipo: "fecha"
          alias: ["Fecha", "Fecha y Hora"]
          formato: ["%d/%m/%Y", "%d/%m/%Y %H:%M"]   # día/mes; se prueban en orden
        - nombre: "peso"
          tipo: "entero"
          obligatoria: false
          puede_faltar: true               # hay fuentes que no traen la columna

Los encabezados se comparan sin tildes, mayúsculas ni espacios repetidos, y un
alias puede terminar en * para encabezados largos ("Incidencias en Clínica*").
"""

import logging
import re
import unicodedata
from dataclasses import dataclass
from fnmatch import fnmatchcase

import pandas as pd

from src.sql_utils import validar_identificador

logger = logging.getLogger(__name__)

TIPOS_ADMITIDOS = {"texto", "entero", "decimal", "fecha", "booleano"}

CLAVES_COLUMNA = {
    "nombre",
    "tipo",
    "etiqueta",
    "obligatoria",
    "derivada",
    "longitud_max",
    "descripcion",
    "seudonimizar",
    "alias",
    "puede_faltar",
    "formato",
    "catalogo",
}

# Longitud de un seudónimo HMAC-SHA256 en hexadecimal (src/seudonimizacion.py)
LONGITUD_SEUDONIMO = 64


@dataclass(frozen=True)
class Columna:
    nombre: str
    tipo: str
    obligatoria: bool = True
    derivada: bool = False
    longitud_max: int | None = None
    descripcion: str | None = None
    etiqueta: str | None = None  # nombre legible para los mensajes de validación
    seudonimizar: bool = False   # se guarda como seudónimo HMAC (datos personales)
    alias: tuple[str, ...] = ()  # otros encabezados posibles en el origen
    puede_faltar: bool = False   # una fuente puede no traer la columna (queda vacía)
    formato: tuple[str, ...] = ()  # formatos de fecha (strftime), en orden
    catalogo: str | None = None  # unifica escrituras con un catálogo (src/catalogos.py)

    def a_fecha(self, serie: pd.Series) -> pd.Series:
        """
        Convierte a fecha con los formatos declarados. NaT si ninguno sirve o si el
        año está fuera de ANIOS_VALIDOS (p. ej. '11/03/0204', un error de digitación).
        """
        if not self.formato:
            return _en_rango(pd.to_datetime(serie, errors="coerce"))
        texto = serie.astype("string").str.strip()
        resultado = pd.Series(pd.NaT, index=serie.index, dtype="datetime64[ns]")
        for formato in self.formato:
            faltan = resultado.isna()
            if not faltan.any():
                break
            resultado[faltan] = _en_rango(
                pd.to_datetime(texto[faltan], format=formato, errors="coerce")
            )
        return resultado


# Años admitidos en columnas de fecha: fuera de este rango es un error de digitación
ANIOS_VALIDOS = (1900, 2100)


def _en_rango(fechas: pd.Series) -> pd.Series:
    """Fechas fuera de ANIOS_VALIDOS -> NaT, en resolución de nanosegundos."""
    fechas = pd.Series(fechas)
    validas = fechas.notna() & fechas.dt.year.between(*ANIOS_VALIDOS)
    return fechas.where(validas).astype("datetime64[ns]")


def normalizar_encabezado(texto: str) -> str:
    """'  Técnica  Anestésica ' -> 'tecnica anestesica' (sin tildes ni espacios repetidos)."""
    sin_tildes = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[\s_]+", " ", sin_tildes).strip().casefold()


@dataclass(frozen=True)
class Esquema:
    columnas: tuple[Columna, ...]

    # ---------------------------------------------------------------
    # Consultas
    # ---------------------------------------------------------------

    @property
    def nombres(self) -> list[str]:
        return [c.nombre for c in self.columnas]

    @property
    def obligatorias(self) -> list[str]:
        return [c.nombre for c in self.columnas if c.obligatoria]

    @property
    def de_fuente(self) -> list[str]:
        """Columnas que deben venir en cada archivo de origen."""
        return [c.nombre for c in self.columnas if not c.derivada]

    @property
    def seudonimizadas(self) -> list[str]:
        return [c.nombre for c in self.columnas if c.seudonimizar]

    def de_tipo(self, *tipos: str) -> list[str]:
        return [c.nombre for c in self.columnas if c.tipo in tipos]

    def columna(self, nombre: str) -> Columna:
        for columna in self.columnas:
            if columna.nombre == nombre:
                return columna
        raise KeyError(f"La columna '{nombre}' no está en el esquema")

    def dtypes_lectura(self) -> dict[str, type]:
        """
        Tipos para pd.read_csv. Solo se fuerzan las columnas de texto
        (para conservar ceros iniciales como en '001001'); el resto se
        convierte y valida después, para poder informar qué filas fallan.
        """
        return {nombre: str for nombre in self.de_tipo("texto")}

    # ---------------------------------------------------------------
    # Verificaciones
    # ---------------------------------------------------------------

    @property
    def usa_alias(self) -> bool:
        return any(c.alias for c in self.columnas)

    def mapa_encabezados(self, encabezados, origen: str = "") -> dict[str, str]:
        """
        {encabezado del origen: columna del esquema}. Una columna coincide con su
        propio nombre o con uno de sus alias (comparados sin tildes, mayúsculas ni
        espacios repetidos; un alias con * admite el resto del texto).
        """

        mapa: dict[str, str] = {}
        for columna in self.columnas:
            if columna.derivada:
                continue
            patrones = [normalizar_encabezado(p) for p in (columna.nombre, *columna.alias)]
            coincidentes = [
                e for e in encabezados
                if any(fnmatchcase(normalizar_encabezado(e), p) for p in patrones)
            ]
            if len(coincidentes) > 1:
                raise ValueError(
                    f"En la fuente '{origen}', varios encabezados corresponden a la columna "
                    f"'{columna.nombre}': {coincidentes}. Ajuste sus alias."
                )
            for encabezado in coincidentes:
                if encabezado in mapa:
                    raise ValueError(
                        f"En la fuente '{origen}', el encabezado '{encabezado}' corresponde a "
                        f"'{mapa[encabezado]}' y a '{columna.nombre}'. Ajuste sus alias."
                    )
                mapa[encabezado] = columna.nombre
        return mapa

    def ajustar_columnas_fuente(self, df: pd.DataFrame, origen: str) -> pd.DataFrame:
        """
        Renombra los encabezados del origen a las columnas del esquema (nombre o
        alias), comprueba que estén todas (salvo derivadas y las que pueden faltar)
        y descarta, avisando, las que sobran. Devuelve las columnas en el orden
        del esquema.
        """

        mapa = self.mapa_encabezados(list(df.columns), origen)
        df = df.rename(columns=mapa)

        faltantes = [
            c.nombre for c in self.columnas
            if not c.derivada and not c.puede_faltar and c.nombre not in df.columns
        ]

        if faltantes:
            raise ValueError(
                f"La fuente '{origen}' no tiene las columnas requeridas por "
                f"el esquema: {faltantes}. Columnas encontradas: {list(df.columns)}"
            )

        sobrantes = [c for c in df.columns if c not in self.de_fuente]

        if sobrantes:
            logger.warning(
                "La fuente '%s' trae columnas que no están en el esquema y se "
                "descartan: %s",
                origen,
                sobrantes,
            )

        ausentes = [c for c in self.de_fuente if c not in df.columns]
        if ausentes:
            logger.info("La fuente '%s' no trae %s: quedan vacías.", origen, ausentes)

        return df.reindex(columns=self.de_fuente)

    def validar_clave(self, clave: list[str]) -> None:
        faltantes = [c for c in clave if c not in self.nombres]

        if faltantes:
            raise ValueError(
                f"La clave de negocio usa columnas que no están en el esquema: {faltantes}"
            )

    # ---------------------------------------------------------------
    # Conversión de tipos
    # ---------------------------------------------------------------

    def convertir_tipos(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Convierte las columnas a su tipo final para la carga en la base
        de datos. Se aplica a datos ya validados.
        """

        df = df.copy()

        for columna in self.columnas:
            if columna.nombre not in df.columns:
                continue

            serie = df[columna.nombre]

            vacio = serie.isna() | serie.astype(str).str.strip().eq("")

            if columna.tipo == "fecha":
                convertida = columna.a_fecha(serie.where(~vacio)).dt.date
            elif columna.tipo == "entero":
                convertida = pd.to_numeric(serie.where(~vacio)).astype("Int64")
            elif columna.tipo == "decimal":
                convertida = pd.to_numeric(serie.where(~vacio)).astype("float64")
            elif columna.tipo == "booleano":
                convertida = serie.where(~vacio).map(_a_booleano)
            else:
                convertida = serie.astype(str)

            if vacio.any():
                # Un valor vacío se guarda como NULL (nunca como "nan" ni NaT)
                convertida = convertida.astype(object).where(~vacio, None)
            elif columna.tipo == "entero":
                convertida = convertida.astype("int64")

            df[columna.nombre] = convertida

        return df


def _a_booleano(valor):
    if isinstance(valor, bool):
        return valor
    if valor is None or (isinstance(valor, float) and pd.isna(valor)) or valor is pd.NA:
        return None

    texto = str(valor).strip().lower()

    if texto in {"true", "1", "si", "sí", "s", "yes", "y", "verdadero"}:
        return True
    if texto in {"false", "0", "no", "n", "falso"}:
        return False

    raise ValueError(f"Valor booleano no reconocido: {valor!r}")


def construir_esquema(definicion: dict) -> Esquema:
    """Crea y valida un Esquema a partir de la sección 'esquema' de config.yaml."""

    if not isinstance(definicion, dict) or not definicion.get("columnas"):
        raise ValueError("La sección 'esquema' debe definir una lista 'columnas'.")

    columnas = []
    vistos = set()

    for indice, item in enumerate(definicion["columnas"], start=1):
        if not isinstance(item, dict) or "nombre" not in item or "tipo" not in item:
            raise ValueError(
                f"Columna #{indice} del esquema inválida: {item!r}. "
                "Cada columna requiere 'nombre' y 'tipo'."
            )

        desconocidas = set(item) - CLAVES_COLUMNA

        if desconocidas:
            raise ValueError(
                f"La columna '{item['nombre']}' tiene propiedades desconocidas: "
                f"{sorted(desconocidas)}. Permitidas: {sorted(CLAVES_COLUMNA)}"
            )

        validar_identificador(item["nombre"], "Nombre de columna del esquema")

        if item["tipo"] not in TIPOS_ADMITIDOS:
            raise ValueError(
                f"Tipo '{item['tipo']}' no admitido en la columna '{item['nombre']}'. "
                f"Tipos admitidos: {sorted(TIPOS_ADMITIDOS)}"
            )

        if item["nombre"] in vistos:
            raise ValueError(f"Columna duplicada en el esquema: {item['nombre']}")

        if item.get("seudonimizar"):
            if item["tipo"] != "texto":
                raise ValueError(
                    f"La columna '{item['nombre']}' tiene 'seudonimizar: true': "
                    "solo se admite en columnas de tipo texto."
                )

            if item.get("longitud_max") and item["longitud_max"] < LONGITUD_SEUDONIMO:
                raise ValueError(
                    f"La columna '{item['nombre']}' se seudonimiza (seudónimo de "
                    f"{LONGITUD_SEUDONIMO} caracteres): su longitud_max debe ser al menos "
                    f"{LONGITUD_SEUDONIMO}, y la columna de la tabla también."
                )

        for clave in ("alias", "formato"):
            valor = item.get(clave)
            if valor is None:
                continue
            if isinstance(valor, str):
                valor = [valor]
            if not isinstance(valor, list) or not all(isinstance(v, str) and v for v in valor):
                raise ValueError(
                    f"'{clave}' de la columna '{item['nombre']}' debe ser un texto "
                    "o una lista de textos."
                )
            item = {**item, clave: tuple(valor)}

        if item.get("formato") and item["tipo"] != "fecha":
            raise ValueError(
                f"La columna '{item['nombre']}' tiene 'formato', que solo se admite "
                "en columnas de tipo fecha."
            )

        if item.get("catalogo") is not None and (
            item["tipo"] != "texto" or not isinstance(item["catalogo"], str)
        ):
            raise ValueError(
                f"La columna '{item['nombre']}': 'catalogo' solo se admite en columnas "
                "de tipo texto y debe ser el nombre de un catálogo."
            )

        if item.get("puede_faltar") and item.get("obligatoria", True):
            raise ValueError(
                f"La columna '{item['nombre']}' tiene 'puede_faltar: true': debe ser "
                "'obligatoria: false' (en las fuentes que no la traen queda vacía)."
            )

        vistos.add(item["nombre"])
        columnas.append(Columna(**item))

    return Esquema(columnas=tuple(columnas))


def obtener_esquema(config: dict) -> Esquema:
    """Esquema del pipeline, validado contra la clave de negocio configurada."""

    if "esquema" not in config:
        raise ValueError("config.yaml no contiene la sección 'esquema'.")

    esquema = construir_esquema(config["esquema"])

    clave = config.get("pipeline", {}).get("clave_negocio")

    if clave:
        esquema.validar_clave(clave)

    return esquema
