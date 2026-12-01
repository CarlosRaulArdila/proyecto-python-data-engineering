
import os
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dags"))

import etl_respaldos as r  # noqa: E402

AHORA = datetime(2026, 11, 30, 7, 0, tzinfo=UTC)


def crear_respaldo(carpeta, base, dias_atras):
    marca = (AHORA - timedelta(days=dias_atras)).strftime("%Y%m%dT%H%M%SZ")
    ruta = carpeta / f"{base}__{marca}.dump"
    ruta.write_bytes(b"x")
    ruta.with_suffix(".sha256").write_text("h", encoding="utf-8")
    return ruta.name


def test_retencion_por_antiguedad_con_minimo_por_base(tmp_path):

    warehouse = [crear_respaldo(tmp_path, "warehouse", d) for d in (0, 1, 15, 20)]
    metadatos = [crear_respaldo(tmp_path, "metadatos", d) for d in (30, 40, 50, 60)]
    (tmp_path / "otro_archivo.dump").write_bytes(b"no es un respaldo")

    borrados = r.aplicar_retencion(tmp_path, dias=14, minimo=3, ahora=AHORA)

    # warehouse: el de 20 días sobra (hay 3 más recientes); el de 15 se conserva por el mínimo
    # metadatos: todos viejos, pero se conservan los 3 más recientes (el DAG pudo estar detenido)
    assert borrados == sorted([warehouse[3], metadatos[3]])
    assert not (tmp_path / warehouse[3]).with_suffix(".sha256").exists()
    assert (tmp_path / "otro_archivo.dump").exists()


def test_credenciales_desde_el_entorno(monkeypatch):

    for clave in ("HOST", "USUARIO", "CLAVE", "BASE"):
        monkeypatch.setenv(f"RESPALDO_WAREHOUSE_{clave}", clave.lower())

    base = r.BaseDeDatos.desde_entorno("warehouse")
    assert (base.host, base.puerto, base.nombre) == ("host", "5432", "base")
    assert base.entorno()["PGPASSWORD"] == "clave"
    assert "clave" not in base.conexion()  # la clave nunca va en la línea de comandos

    monkeypatch.delenv("RESPALDO_WAREHOUSE_CLAVE")
    with pytest.raises(RuntimeError, match="RESPALDO_WAREHOUSE_CLAVE"):
        r.BaseDeDatos.desde_entorno("warehouse")


def test_herramienta_de_la_misma_version_que_el_servidor(tmp_path, monkeypatch):

    (tmp_path / "16" / "bin").mkdir(parents=True)
    (tmp_path / "16" / "bin" / "pg_dump").write_text("", encoding="utf-8")
    monkeypatch.setenv("RESPALDO_CLIENTES_PG", str(tmp_path))

    assert r.herramienta("pg_dump", 16) == str(tmp_path / "16" / "bin" / "pg_dump")


def test_en_el_path_solo_se_acepta_la_misma_version(tmp_path, monkeypatch):

    monkeypatch.setenv("RESPALDO_CLIENTES_PG", str(tmp_path / "no_hay"))
    monkeypatch.setattr(r, "version_cliente", lambda programa: 18)

    assert r.herramienta("pg_restore", 18) == "pg_restore"
    with pytest.raises(RuntimeError, match="postgresql-client-16"):
        r.herramienta("pg_restore", 16)  # uno más nuevo no sirve: respaldo irrestaurable


def test_version_cliente(tmp_path):

    programa = tmp_path / "pg_dump"
    programa.write_text("#!/bin/sh\necho 'pg_dump (PostgreSQL) 16.15 (Ubuntu 16.15-1)'\n")
    programa.chmod(0o755)

    if os.name != "nt":
        assert r.version_cliente(str(programa)) == 16
    assert r.version_cliente(str(tmp_path / "no_existe")) is None


# ---------------------------------------------------------------
# Con PostgreSQL real (pruebas de integración)
# ---------------------------------------------------------------

con_postgres = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION_TESTS") != "1" or not shutil.which("pg_dump"),
    reason="Requiere RUN_INTEGRATION_TESTS=1, DB_* de un usuario con CREATEDB y pg_dump",
)


@pytest.fixture
def base_de_prueba():
    """Una base pequeña con dos esquemas, creada y borrada para la prueba."""

    admin = r.BaseDeDatos(
        alias="warehouse", host=os.environ["DB_HOST"], puerto=os.getenv("DB_PORT", "5432"),
        usuario=os.environ["DB_USER"], clave=os.environ["DB_PASSWORD"],
        nombre="respaldo_prueba_etl",
    )
    psql = ["psql", "--no-password", "-X", "-v", "ON_ERROR_STOP=1"]
    r.ejecutar([*psql, *admin.conexion("postgres"),
                "-c", "DROP DATABASE IF EXISTS respaldo_prueba_etl WITH (FORCE)",
                "-c", "CREATE DATABASE respaldo_prueba_etl"], admin)
    r.ejecutar([*psql, *admin.conexion(), "-c", """
        CREATE SCHEMA gold;
        CREATE TABLE public.silver (id int, valor text);
        INSERT INTO public.silver SELECT g, md5(g::text) FROM generate_series(1, 500) g;
        CREATE TABLE gold.hechos (id int);
        INSERT INTO gold.hechos SELECT generate_series(1, 42);
    """], admin)
    yield admin
    r.ejecutar([*psql, *admin.conexion("postgres"),
                "-c", "DROP DATABASE IF EXISTS respaldo_prueba_etl WITH (FORCE)"], admin)


@pytest.mark.integracion
@con_postgres
def test_respaldo_y_restauracion_verificada(base_de_prueba, tmp_path):

    respaldo = r.respaldar(base_de_prueba, tmp_path, ahora=AHORA)

    assert r.version_servidor(base_de_prueba) >= 14
    assert respaldo.name == "warehouse__20261130T070000Z.dump"
    huella = respaldo.with_suffix(".sha256").read_text(encoding="utf-8").split()[0]
    assert huella == r.sha256(respaldo)

    resumen = r.verificar_restauracion(base_de_prueba, respaldo)
    assert resumen == {"tablas": 2, "filas": 542, "distintas": []}

    # La base temporal de la prueba se elimina siempre
    bases = r.ejecutar(["psql", "--no-password", "-X", "-A", "-t",
                        *base_de_prueba.conexion("postgres"),
                        "-c", "SELECT datname FROM pg_database"], base_de_prueba)
    assert "respaldo_prueba_etl__prueba_restauracion" not in bases


@pytest.mark.integracion
@con_postgres
def test_un_respaldo_danado_no_pasa_la_verificacion(base_de_prueba, tmp_path):

    respaldo = r.respaldar(base_de_prueba, tmp_path, ahora=AHORA)
    respaldo.write_bytes(respaldo.read_bytes()[: respaldo.stat().st_size // 2])  # truncado

    with pytest.raises(RuntimeError, match="pg_restore"):
        r.verificar_restauracion(base_de_prueba, respaldo)


@pytest.mark.integracion
@con_postgres
def test_si_pg_dump_falla_no_queda_un_archivo_a_medias(base_de_prueba, tmp_path):

    mala = r.BaseDeDatos(**{**base_de_prueba.__dict__, "nombre": "no_existe_esta_base"})

    with pytest.raises(RuntimeError, match="pg_dump"):
        r.respaldar(mala, tmp_path, ahora=AHORA)

    assert list(tmp_path.iterdir()) == []
