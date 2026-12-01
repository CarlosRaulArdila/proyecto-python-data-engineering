"""
Lógica de los respaldos de bases de datos (sin dependencias de Airflow).

La usa el DAG respaldo_bases_datos (dags/respaldo_bases_datos.py):

    respaldar_warehouse ─┐
    respaldar_metadatos ─┼─> verificar_restauracion ─> aplicar_retencion
                         ┘

- pg_dump en formato custom (-Fc, comprimido) + archivo .sha256 por respaldo.
- Verificación real: el respaldo del warehouse se restaura en una base temporal
  y se comparan las filas de cada tabla con la base original.
- Retención por antigüedad, conservando siempre los N respaldos más recientes de
  cada base (aunque el DAG lleve tiempo sin correr).
- pg_dump y pg_restore de la MISMA versión mayor que el servidor: una versión más
  nueva escribe instrucciones que un servidor más viejo no entiende al restaurar
  (p. ej. pg_dump 17+ escribe SET transaction_timeout, desconocido en PostgreSQL 16).

Credenciales: variables de entorno del scheduler (nunca en el código):
    RESPALDO_WAREHOUSE_HOST/PUERTO/USUARIO/CLAVE/BASE
    RESPALDO_METADATOS_HOST/PUERTO/USUARIO/CLAVE/BASE
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

CARPETA_POR_DEFECTO = "/opt/airflow/respaldos"
DIRECTORIO_CLIENTES_PG = "/usr/lib/postgresql"  # /usr/lib/postgresql/<versión>/bin
PATRON_RESPALDO = re.compile(r"^(?P<base>[a-z0-9_]+)__(?P<fecha>\d{8}T\d{6}Z)\.dump$")


@dataclass(frozen=True)
class BaseDeDatos:
    alias: str          # "warehouse" o "metadatos"
    host: str
    puerto: str
    usuario: str
    clave: str
    nombre: str

    @classmethod
    def desde_entorno(cls, alias: str) -> BaseDeDatos:
        prefijo = f"RESPALDO_{alias.upper()}_"
        faltantes = [v for v in ("HOST", "USUARIO", "CLAVE", "BASE") if not os.getenv(prefijo + v)]

        if faltantes:
            raise RuntimeError(
                f"Faltan variables de entorno para respaldar '{alias}': "
                + ", ".join(prefijo + v for v in faltantes)
            )

        return cls(
            alias=alias,
            host=os.environ[prefijo + "HOST"],
            puerto=os.getenv(prefijo + "PUERTO", "5432"),
            usuario=os.environ[prefijo + "USUARIO"],
            clave=os.environ[prefijo + "CLAVE"],
            nombre=os.environ[prefijo + "BASE"],
        )

    def entorno(self) -> dict:
        """Entorno para los clientes de PostgreSQL (la clave nunca va en la línea de comandos)."""
        return {**os.environ, "PGPASSWORD": self.clave, "PGCONNECT_TIMEOUT": "15"}

    def conexion(self, base: str | None = None) -> list[str]:
        return ["-h", self.host, "-p", self.puerto, "-U", self.usuario, "-d", base or self.nombre]


def version_servidor(base: BaseDeDatos) -> int:
    """Versión mayor del servidor PostgreSQL (16, 17...)."""

    salida = ejecutar(
        ["psql", "--no-password", "-X", "-A", "-t", *base.conexion("postgres"),
         "-c", "SHOW server_version_num"],
        base,
    )
    return int(salida.strip()) // 10000


def version_cliente(programa: str) -> int | None:
    """Versión mayor de un cliente de PostgreSQL (p. ej. 'pg_dump (PostgreSQL) 16.4' -> 16)."""

    try:
        salida = subprocess.run([programa, "--version"], capture_output=True, text=True).stdout
    except OSError:
        return None
    coincidencia = re.search(r"\)\s+(\d+)", salida)
    return int(coincidencia.group(1)) if coincidencia else None


def herramienta(nombre: str, version: int) -> str:
    """
    Ruta de pg_dump/pg_restore de la MISMA versión mayor que el servidor.

    Primero busca /usr/lib/postgresql/<versión>/bin; si no está, acepta el del PATH
    solo si es de esa versión. Con otra versión falla: un pg_dump más nuevo genera
    respaldos que el servidor no puede restaurar (p. ej. SET transaction_timeout en
    PostgreSQL 16), y uno más viejo no puede respaldarlo.
    """

    directorio = Path(os.getenv("RESPALDO_CLIENTES_PG", DIRECTORIO_CLIENTES_PG))
    ruta = directorio / str(version) / "bin" / nombre

    if ruta.exists():
        return str(ruta)

    encontrada = version_cliente(nombre)
    if encontrada == version:
        return nombre

    raise RuntimeError(
        f"Se necesita {nombre} {version} (la versión del servidor) y no está instalado"
        f" (en el PATH: {encontrada or 'ninguno'}). Instale postgresql-client-{version}."
    )


def carpeta_respaldos() -> Path:
    return Path(os.getenv("RESPALDO_CARPETA", CARPETA_POR_DEFECTO))


def ejecutar(comando: list[str], base: BaseDeDatos) -> str:
    resultado = subprocess.run(comando, env=base.entorno(), capture_output=True, text=True)

    if resultado.returncode != 0:
        raise RuntimeError(f"{comando[0]} falló: {resultado.stderr.strip()[:500]}")

    return resultado.stdout


def sha256(ruta: Path) -> str:
    huella = hashlib.sha256()
    with ruta.open("rb") as archivo:
        for bloque in iter(lambda: archivo.read(1024 * 1024), b""):
            huella.update(bloque)
    return huella.hexdigest()


# ---------------------------------------------------------------
# Respaldo
# ---------------------------------------------------------------

def respaldar(
    base: BaseDeDatos, carpeta: Path | None = None, ahora: datetime | None = None
) -> Path:
    """pg_dump -Fc a <carpeta>/<alias>__<AAAAMMDDTHHMMSSZ>.dump (+ .sha256)."""

    carpeta = carpeta or carpeta_respaldos()
    carpeta.mkdir(parents=True, exist_ok=True)
    marca = (ahora or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    destino = carpeta / f"{base.alias}__{marca}.dump"
    temporal = destino.with_suffix(".dump.tmp")

    version = version_servidor(base)

    try:
        ejecutar([herramienta("pg_dump", version), "-Fc", "--no-password", *base.conexion(),
                  "-f", str(temporal)], base)
        # El catálogo debe poder leerse: detecta archivos truncados o corruptos
        ejecutar([herramienta("pg_restore", version), "--list", str(temporal)], base)
    except Exception:
        temporal.unlink(missing_ok=True)
        raise

    os.replace(temporal, destino)
    huella = f"{sha256(destino)}  {destino.name}\n"
    destino.with_suffix(".sha256").write_text(huella, encoding="utf-8")

    logger.info(
        "Respaldo de %s (PostgreSQL %s): %s (%.1f MB)",
        base.alias, version, destino, destino.stat().st_size / 1e6,
    )
    return destino


# ---------------------------------------------------------------
# Verificación por restauración
# ---------------------------------------------------------------

CONSULTA_CONTEOS = r"""
SELECT n.nspname || '.' || c.relname
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname NOT LIKE 'pg\_%'
ORDER BY 1
"""


def conteos(base: BaseDeDatos, nombre: str) -> dict[str, int]:
    """Filas exactas de cada tabla de la base."""

    psql = ["psql", "--no-password", "-X", "-A", "-t", *base.conexion(nombre)]
    tablas = ejecutar([*psql, "-c", CONSULTA_CONTEOS], base).split()

    if not tablas:
        return {}

    def citar(tabla: str) -> str:
        return ".".join(f'"{parte}"' for parte in tabla.split("."))

    consulta = " UNION ALL ".join(
        f"SELECT '{tabla}', count(*) FROM {citar(tabla)}" for tabla in tablas
    )
    filas = ejecutar([*psql, "-F", "\t", "-c", consulta], base)
    return {t: int(n) for t, n in (linea.split("\t") for linea in filas.splitlines() if linea)}


def verificar_restauracion(base: BaseDeDatos, respaldo: Path) -> dict:
    """
    Restaura el respaldo en una base temporal y compara filas tabla por tabla con
    la base original. Las tablas que cambiaron después del respaldo (por ejemplo, si
    un pipeline corrió en medio) se informan pero no hacen fallar la verificación;
    sí falla si falta una tabla o si la restauración no termina.
    """

    temporal = f"{base.nombre}__prueba_restauracion"
    mantenimiento = "postgres"

    ejecutar(["psql", "--no-password", "-X", *base.conexion(mantenimiento),
              "-c", f'DROP DATABASE IF EXISTS "{temporal}" WITH (FORCE)'], base)
    ejecutar(["psql", "--no-password", "-X", *base.conexion(mantenimiento),
              "-c", f'CREATE DATABASE "{temporal}"'], base)

    try:
        ejecutar([herramienta("pg_restore", version_servidor(base)), "--no-password",
                  "--exit-on-error", "--no-owner", *base.conexion(temporal), str(respaldo)], base)

        originales = conteos(base, base.nombre)
        restaurados = conteos(base, temporal)
    finally:
        ejecutar(["psql", "--no-password", "-X", *base.conexion(mantenimiento),
                  "-c", f'DROP DATABASE IF EXISTS "{temporal}" WITH (FORCE)'], base)

    faltantes = sorted(set(originales) - set(restaurados))
    distintas = sorted(
        t for t in originales if t in restaurados and originales[t] != restaurados[t]
    )

    if faltantes:
        raise RuntimeError(f"El respaldo no contiene las tablas: {', '.join(faltantes)}")

    if distintas:
        logger.warning("Tablas que cambiaron después del respaldo: %s", ", ".join(distintas))

    resumen = {
        "tablas": len(restaurados), "filas": sum(restaurados.values()), "distintas": distintas
    }
    logger.info("Restauración verificada (%s): %s", respaldo.name, resumen)
    return resumen


# ---------------------------------------------------------------
# Retención
# ---------------------------------------------------------------

def aplicar_retencion(
    carpeta: Path | None = None,
    dias: int = 14,
    minimo: int = 3,
    ahora: datetime | None = None,
) -> list[str]:
    """Borra respaldos de más de `dias`; conserva siempre los `minimo` más recientes por base."""

    carpeta = carpeta or carpeta_respaldos()
    ahora = ahora or datetime.now(UTC)
    limite = ahora - timedelta(days=dias)
    por_base: dict[str, list[tuple[datetime, Path]]] = {}

    for ruta in carpeta.glob("*.dump"):
        coincide = PATRON_RESPALDO.match(ruta.name)
        if coincide:
            fecha = datetime.strptime(coincide["fecha"], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
            por_base.setdefault(coincide["base"], []).append((fecha, ruta))

    borrados = []

    for respaldos in por_base.values():
        respaldos.sort(reverse=True)  # más reciente primero
        for fecha, ruta in respaldos[minimo:]:
            if fecha < limite:
                ruta.unlink()
                ruta.with_suffix(".sha256").unlink(missing_ok=True)
                borrados.append(ruta.name)

    logger.info("Retención (%s días, mínimo %s por base): %s borrados", dias, minimo, len(borrados))
    return sorted(borrados)
