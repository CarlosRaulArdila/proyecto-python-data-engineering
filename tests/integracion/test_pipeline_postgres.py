"""
Pruebas de integración end-to-end contra un PostgreSQL real.

Se ejecutan solo con RUN_INTEGRATION_TESTS=1 y DB_* apuntando a una
base de datos DESECHABLE cuyo nombre termine en "_test": las pruebas
eliminan y recrean las tablas del proyecto.

    RUN_INTEGRATION_TESTS=1 DB_NAME=hospital_dw_test ... pytest -m integracion
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from sqlalchemy import create_engine, text

from src.conexion_db import construir_url
from src.seudonimizacion import seudonimizar_valor


def seudonimo(valor):
    """Seudónimo que el pipeline guarda para un número de historia de prueba."""
    return seudonimizar_valor(valor, os.environ["ETL_SEUDONIMIZACION_SECRET"].encode())

RAIZ = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.integracion,
    pytest.mark.skipif(
        os.getenv("RUN_INTEGRATION_TESTS") != "1",
        reason="Defina RUN_INTEGRATION_TESTS=1 para ejecutar las pruebas de integración",
    ),
]

DDL_VERSION_ANTERIOR = """
CREATE TABLE hospital_registros (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    numero_historia VARCHAR(20) NOT NULL,
    fecha DATE NOT NULL,
    edad INTEGER NOT NULL,
    especialidad VARCHAR(50) NOT NULL,
    tecnica_anestesica VARCHAR(50) NOT NULL,
    duracion_minutos INTEGER NOT NULL,
    hospital_origen VARCHAR(100) NOT NULL
);
"""


@pytest.fixture(scope="module")
def engine():
    if not os.getenv("DB_NAME", "").endswith("_test"):
        pytest.fail(
            "Por seguridad, DB_NAME debe terminar en '_test' "
            "(las pruebas eliminan tablas)."
        )

    motor = create_engine(construir_url())
    yield motor
    motor.dispose()


def reiniciar_base(engine):
    with engine.begin() as conexion:
        conexion.execute(text(
            "DROP TABLE IF EXISTS public.hospital_registros, "
            "public.etl_auditoria, public.etl_migraciones, public.etl_archivos_procesados, "
            "public.etl_rechazos CASCADE"
        ))


def ejecutar(modulo, entorno_extra=None):
    entorno = {**os.environ, **(entorno_extra or {})}

    return subprocess.run(
        [sys.executable, "-m", modulo],
        cwd=RAIZ,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.fixture
def proyecto_temporal(tmp_path):
    """Config apuntando a carpetas temporales con los CSV de ejemplo."""

    return crear_proyecto(tmp_path)


def crear_proyecto(tmp_path, ajustar=None):
    config = yaml.safe_load((RAIZ / "config" / "config.yaml").read_text(encoding="utf-8"))

    raw = tmp_path / "raw"
    raw.mkdir()

    for fuente in config["fuentes"]:
        shutil.copy(RAIZ / "tests" / "datos" / fuente["archivo"], raw / fuente["archivo"])

    # Bronze en una carpeta temporal (las pruebas no necesitan S3)
    config["bronze"] = {"ruta": str(tmp_path / "bronze")}
    config["rutas"] = {
        "raw": str(raw),
        "processed": str(tmp_path / "processed"),
        "rejected": str(tmp_path / "rejected"),
        "logs": str(tmp_path / "logs"),
    }

    if ajustar:
        ajustar(config)

    ruta_config = tmp_path / "config.yaml"
    ruta_config.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")

    return {"ETL_CONFIG_PATH": str(ruta_config)}, raw


def test_migraciones_actualizan_una_base_de_la_version_anterior(engine):

    reiniciar_base(engine)

    with engine.begin() as conexion:
        conexion.execute(text(DDL_VERSION_ANTERIOR))
        conexion.execute(text(
            "INSERT INTO hospital_registros (numero_historia, fecha, edad, especialidad, "
            "tecnica_anestesica, duracion_minutos, hospital_origen) "
            "VALUES ('999', '2026-01-01', 50, 'Cirugia', 'General', 60, 'Hospital 1')"
        ))

    primera = ejecutar("src.migrar")
    assert primera.returncode == 0, primera.stdout + primera.stderr

    segunda = ejecutar("src.migrar")
    assert segunda.returncode == 0, segunda.stdout + segunda.stderr
    assert "No hay migraciones pendientes" in segunda.stdout

    with engine.connect() as conexion:
        versiones = conexion.execute(
            text("SELECT version FROM etl_migraciones ORDER BY version")
        ).scalars().all()
        filas = conexion.execute(text("SELECT count(*) FROM hospital_registros")).scalar()
        columnas = set(conexion.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'hospital_registros'"
        )).scalars())

    assert versiones == [1, 2, 3, 4, 5, 6, 7, 8]
    assert filas == 1
    assert {"fecha_creacion", "fecha_actualizacion"} <= columnas


def test_pipeline_completo_idempotente_e_incremental(engine, proyecto_temporal):

    entorno, raw = proyecto_temporal

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    # 1. Primera carga: 15 extraídos, 12 limpios, 3 rechazados, 12 insertados
    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    with engine.connect() as conexion:
        assert conexion.execute(text("SELECT count(*) FROM hospital_registros")).scalar() == 12
        auditoria = conexion.execute(text(
            "SELECT estado, registros_extraidos, registros_limpios, "
            "registros_rechazados, operaciones_bd "
            "FROM etl_auditoria ORDER BY id DESC LIMIT 1"
        )).one()

    assert tuple(auditoria) == ("EXITOSO", 15, 12, 3, 12)

    # 2. Re-ejecución sin cambios: 0 operaciones (idempotencia)
    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    with engine.connect() as conexion:
        operaciones = conexion.execute(text(
            "SELECT operaciones_bd FROM etl_auditoria ORDER BY id DESC LIMIT 1"
        )).scalar()

    assert operaciones == 0

    # 3. Un registro modificado en la fuente: 1 operación (actualización)
    archivo = raw / "hospital_1.csv"
    contenido = archivo.read_text(encoding="utf-8-sig")
    archivo.write_text(
        contenido.replace("001001,2026-01-10,45,", "001001,2026-01-10,46,"),
        encoding="utf-8-sig",
    )

    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    with engine.connect() as conexion:
        operaciones = conexion.execute(text(
            "SELECT operaciones_bd FROM etl_auditoria ORDER BY id DESC LIMIT 1"
        )).scalar()
        edad = conexion.execute(
            text("SELECT edad FROM hospital_registros WHERE numero_historia = :id"),
            {"id": seudonimo("001001")},
        ).scalar()

    assert operaciones == 1
    assert edad == 46


def test_fallo_de_fuente_queda_auditado(engine, proyecto_temporal):

    entorno, raw = proyecto_temporal

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    (raw / "hospital_2.csv").unlink()

    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 1

    with engine.connect() as conexion:
        estado, mensaje = conexion.execute(text(
            "SELECT estado, mensaje_error FROM etl_auditoria ORDER BY id DESC LIMIT 1"
        )).one()

    assert estado == "FALLIDO"
    assert "hospital_2.csv" in mensaje


def consultar(engine, sql):
    with engine.connect() as conexion:
        return conexion.execute(text(sql)).all()


def test_linaje_registra_los_archivos_de_cada_ejecucion(engine, proyecto_temporal):

    entorno, _ = proyecto_temporal

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    filas = consultar(engine, """
        SELECT a.nombre_archivo, a.fuente, a.registros, length(a.hash_sha256)
        FROM etl_archivos_procesados a
        JOIN etl_auditoria e ON e.run_id = a.run_id
        ORDER BY a.nombre_archivo
    """)

    assert [tuple(f) for f in filas] == [
        ("hospital_1.csv", "Hospital 1", 5, 64),
        ("hospital_2.csv", "Hospital 2", 5, 64),
        ("hospital_3.csv", "Hospital 3", 5, 64),
    ]


def test_ingesta_incremental_por_lotes(engine, tmp_path):

    def modo_incremental_con_patrones(config):
        config["ingesta"] = {"modo": "incremental"}
        # Los lotes de esta prueba son pequeños: sin mínimo de registros
        config["calidad"] = {"max_porcentaje_rechazo": 30, "accion": "fallar"}
        config["fuentes"] = [
            {"nombre": "Hospital 1", "patron": "hospital_1*.csv"},
            {"nombre": "Hospital 2", "patron": "hospital_2*.csv"},
            {"nombre": "Hospital 3", "patron": "hospital_3*.csv"},
        ]

    entorno, raw = crear_proyecto(tmp_path, modo_incremental_con_patrones)

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    def ultima_auditoria():
        return tuple(consultar(engine, """
            SELECT estado, registros_extraidos, operaciones_bd
            FROM etl_auditoria ORDER BY id DESC LIMIT 1
        """)[0])

    # 1. Primera ejecución: carga los 3 archivos
    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 0
    assert ultima_auditoria() == ("EXITOSO", 15, 12)

    # 2. Sin archivos nuevos: termina bien sin leer nada
    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "Omitido (ya procesado): hospital_1.csv" in resultado.stdout
    assert ultima_auditoria() == ("EXITOSO", 0, 0)

    # 3. Llega un lote nuevo de Hospital 1: solo se procesa ese archivo
    (raw / "hospital_1_lote_2.csv").write_text(
        "numero_historia,fecha,edad,especialidad,tecnica_anestesica,duracion_minutos\n"
        "001006,2026-02-01,50,Cirugia,General,95\n"
        "001007,2026-02-02,61,Urologia,Regional,70\n",
        encoding="utf-8",
    )

    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert ultima_auditoria() == ("EXITOSO", 2, 2)

    # 4. El mismo contenido con otro nombre también se omite (hash)
    (raw / "hospital_1_lote_2_copia.csv").write_bytes(
        (raw / "hospital_1_lote_2.csv").read_bytes()
    )

    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 0
    assert ultima_auditoria() == ("EXITOSO", 0, 0)

    total = consultar(engine, "SELECT count(*) FROM hospital_registros")[0][0]
    archivos = consultar(engine, "SELECT count(*) FROM etl_archivos_procesados")[0][0]

    assert total == 14
    assert archivos == 4


def test_si_la_carga_falla_los_archivos_no_se_registran(engine, tmp_path):

    def incremental(config):
        config["ingesta"] = {"modo": "incremental"}

    entorno, _ = crear_proyecto(tmp_path, incremental)

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    # Se rompe la tabla destino: la carga fallará
    with engine.begin() as conexion:
        conexion.execute(text("ALTER TABLE hospital_registros RENAME COLUMN edad TO edad_x"))

    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 1
    assert "no tiene las columnas ['edad']" in resultado.stdout

    archivos = consultar(engine, "SELECT count(*) FROM etl_archivos_procesados")[0][0]
    assert archivos == 0

    # Corregida la tabla, la siguiente ejecución vuelve a procesar los archivos
    with engine.begin() as conexion:
        conexion.execute(text("ALTER TABLE hospital_registros RENAME COLUMN edad_x TO edad"))

    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 0

    assert consultar(engine, "SELECT count(*) FROM etl_archivos_procesados")[0][0] == 3
    assert consultar(engine, "SELECT count(*) FROM hospital_registros")[0][0] == 12


def test_umbral_de_calidad_detiene_la_carga(engine, tmp_path):

    def umbral_estricto(config):
        config["ingesta"] = {"modo": "incremental"}
        config["calidad"] = {"max_porcentaje_rechazo": 10, "accion": "fallar"}

    entorno, _ = crear_proyecto(tmp_path, umbral_estricto)

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    # 3 de 15 rechazados = 20 % > 10 %: no debe cargarse nada
    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 1

    estado, mensaje = consultar(
        engine, "SELECT estado, mensaje_error FROM etl_auditoria ORDER BY id DESC LIMIT 1"
    )[0]

    assert estado == "FALLIDO"
    assert "20.0 %" in mensaje and "máximo permitido es 10 %" in mensaje
    assert consultar(engine, "SELECT count(*) FROM hospital_registros")[0][0] == 0

    # Los rechazos que provocaron el fallo quedan guardados para investigarlos
    assert consultar(engine, "SELECT count(*) FROM etl_rechazos")[0][0] == 3
    assert consultar(engine, "SELECT count(*) FROM etl_archivos_procesados")[0][0] == 0


def test_umbral_en_modo_advertir_carga_y_anota(engine, tmp_path):

    def solo_advertir(config):
        config["calidad"] = {"max_porcentaje_rechazo": 10, "accion": "advertir"}

    entorno, _ = crear_proyecto(tmp_path, solo_advertir)

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    estado, advertencias = consultar(
        engine, "SELECT estado, advertencias FROM etl_auditoria ORDER BY id DESC LIMIT 1"
    )[0]

    assert estado == "EXITOSO"
    assert "Se rechazó el 20.0 %" in advertencias
    assert consultar(engine, "SELECT count(*) FROM hospital_registros")[0][0] == 12


def test_historial_de_rechazos(engine, proyecto_temporal):

    entorno, _ = proyecto_temporal

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    for _ in range(2):
        resultado = ejecutar("src.ejecutar_pipeline", entorno)
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    filas = consultar(engine, """
        SELECT r.tipo, r.motivo, r.fuente, r.registro->>'numero_historia'
        FROM etl_rechazos r
        WHERE r.run_id = (SELECT run_id FROM etl_auditoria ORDER BY id DESC LIMIT 1)
    """)

    # El historial de rechazos tampoco guarda el número de historia en claro
    assert sorted(tuple(f) for f in filas) == sorted([
        ("incompleto", "Campos obligatorios vacíos: edad", "Hospital 2", seudonimo("002003")),
        ("incompleto", "Campos obligatorios vacíos: tecnica_anestesica", "Hospital 2",
         seudonimo("002004")),
        ("duplicado", "Registro duplicado exacto", "Hospital 3", seudonimo("003004")),
    ])

    # Cada ejecución conserva su propio historial (no se sobrescribe)
    por_ejecucion = consultar(
        engine, "SELECT run_id, count(*) FROM etl_rechazos GROUP BY run_id"
    )
    assert len(por_ejecucion) == 2
    assert all(cantidad == 3 for _, cantidad in por_ejecucion)

    # El registro original completo se conserva (el vacío queda como null)
    with engine.connect() as conexion:
        registro = conexion.execute(
            text("SELECT registro FROM etl_rechazos "
                 "WHERE registro->>'numero_historia' = :id LIMIT 1"),
            {"id": seudonimo("002003")},
        ).scalar()

    assert registro["edad"] is None
    assert registro["especialidad"] == "Traumatologia"


def test_vistas_de_operacion_y_tablero(engine, proyecto_temporal, tmp_path):

    entorno, raw = proyecto_temporal

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0
    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 0

    (raw / "hospital_2.csv").rename(raw / "oculto.tmp")
    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 1

    salud, ejecuciones_7d, fallidas_7d = consultar(
        engine, "SELECT salud, ejecuciones_7d, fallidas_7d FROM vw_etl_salud"
    )[0]
    assert (salud, ejecuciones_7d, fallidas_7d) == ("FALLANDO", 2, 1)

    dia = consultar(
        engine, "SELECT ejecuciones, exitosas, fallidas, porcentaje_rechazo "
        "FROM vw_etl_calidad_diaria"
    )[0]
    assert (dia[0], dia[1], dia[2], float(dia[3])) == (2, 1, 1, 20.0)

    linaje = consultar(engine, "SELECT count(*) FROM vw_etl_linaje")[0][0]
    assert linaje == 3

    salida = tmp_path / "tablero.html"
    resultado = ejecutar("src.tablero", {**entorno, "ETL_TABLERO_SALIDA": str(salida)})
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


def test_capa_gold_con_dbt(engine, proyecto_temporal):

    entorno, _ = proyecto_temporal

    reiniciar_base(engine)
    with engine.begin() as conexion:
        conexion.execute(text("DROP SCHEMA IF EXISTS gold_hospital CASCADE"))

    assert ejecutar("src.migrar").returncode == 0
    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 0

    resultado = ejecutar("src.transformar", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    conteos = dict(consultar(engine, """
        SELECT 'hechos', count(*) FROM gold_hospital.fct_procedimientos
        UNION ALL SELECT 'hospitales', count(*) FROM gold_hospital.dim_hospital
        UNION ALL SELECT 'especialidades', count(*) FROM gold_hospital.dim_especialidad
    """))
    assert conteos == {"hechos": 12, "hospitales": 3, "especialidades": 3}

    # Una consulta típica de BI sobre el modelo dimensional
    por_hospital = dict(consultar(engine, """
        SELECT h.nombre_hospital, count(*)
        FROM gold_hospital.fct_procedimientos f
        JOIN gold_hospital.dim_hospital h USING (hospital_key)
        GROUP BY 1
    """))
    assert por_hospital == {"Hospital 1": 5, "Hospital 2": 3, "Hospital 3": 4}

    # Re-ejecución sin cambios: idempotente
    assert ejecutar("src.transformar", entorno).returncode == 0
    assert consultar(engine, "SELECT count(*) FROM gold_hospital.fct_procedimientos")[0][0] == 12


def test_seudonimizacion_de_numero_historia(engine, proyecto_temporal, tmp_path):

    entorno, _ = proyecto_temporal

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0
    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    # 1. Ningún valor en claro en la base ni en los archivos intermedios
    valores = {fila[0] for fila in consultar(
        engine, "SELECT numero_historia FROM hospital_registros"
    )}
    assert len(valores) == 12 and all(len(valor) == 64 for valor in valores)
    assert seudonimo("001001") in valores

    intermedios = "".join(
        ruta.read_text(encoding="utf-8-sig")
        for carpeta in ("processed", "rejected")
        for ruta in (tmp_path / carpeta).glob("*.csv")
    )
    assert "001001" not in intermedios and "002003" not in intermedios

    # 2. Sin clave, el pipeline no arranca (no carga datos en claro)
    sin_clave = ejecutar("src.ejecutar_pipeline", {**entorno, "ETL_SEUDONIMIZACION_SECRET": ""})
    assert sin_clave.returncode != 0
    assert "ETL_SEUDONIMIZACION_SECRET" in sin_clave.stdout + sin_clave.stderr


def test_conversion_de_datos_existentes(engine, proyecto_temporal):

    entorno, _ = proyecto_temporal

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    # Datos cargados antes de la seudonimización (en claro)
    with engine.begin() as conexion:
        conexion.execute(text("""
            INSERT INTO hospital_registros (numero_historia, fecha, edad, especialidad,
                tecnica_anestesica, duracion_minutos, hospital_origen)
            VALUES ('001001', '2026-01-10', 45, 'Cirugia', 'General', 90, 'Hospital 1'),
                   ('001002', '2026-01-11', 30, 'Urologia', 'Regional', 60, 'Hospital 1')
        """))
        conexion.execute(text("""
            INSERT INTO etl_rechazos (run_id, pipeline_id, tipo, motivo, fuente, registro)
            VALUES (gen_random_uuid(), 'hospital_etl_pipeline', 'incompleto', 'x', 'Hospital 2',
                    '{"numero_historia": "002003", "edad": null}')
        """))

    convertir = subprocess.run(
        [sys.executable, "-m", "src.seudonimizacion", "--convertir"],
        cwd=RAIZ, env={**os.environ, **entorno}, capture_output=True, text=True, timeout=120,
    )
    assert convertir.returncode == 0, convertir.stdout + convertir.stderr

    assert {f[0] for f in consultar(engine, "SELECT numero_historia FROM hospital_registros")} == {
        seudonimo("001001"), seudonimo("001002")
    }
    assert consultar(engine, "SELECT registro->>'numero_historia' FROM etl_rechazos")[0][0] == (
        seudonimo("002003")
    )

    # Idempotente: una segunda conversión no cambia nada
    otra = subprocess.run(
        [sys.executable, "-m", "src.seudonimizacion", "--convertir"],
        cwd=RAIZ, env={**os.environ, **entorno}, capture_output=True, text=True, timeout=120,
    )
    assert otra.returncode == 0
    assert "0 valores distintos" in otra.stdout + otra.stderr

    # La carga posterior reconoce los registros convertidos (UPSERT, sin duplicar)
    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 0
    assert consultar(engine, "SELECT count(*) FROM hospital_registros")[0][0] == 12


def test_capa_bronze(engine, proyecto_temporal, tmp_path):

    import pyarrow.parquet as pq

    entorno, _ = proyecto_temporal

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0

    # Modo completa: se releen todos los archivos en cada ejecución,
    # pero Bronze guarda cada uno una sola vez
    for _ in range(2):
        resultado = ejecutar("src.ejecutar_pipeline", entorno)
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    archivos = sorted((tmp_path / "bronze").rglob("*.parquet"))
    assert len(archivos) == 3
    assert {a.parent.parent.name for a in archivos} == {
        "fuente=Hospital_1", "fuente=Hospital_2", "fuente=Hospital_3"
    }

    tabla = pq.read_table(archivos[0]).to_pylist()
    assert all(len(fila["numero_historia"]) == 64 for fila in tabla if fila["numero_historia"])
    assert {"_hash_sha256", "_run_id", "_fecha_ingesta", "_fila"} <= set(tabla[0])


def test_reproceso_desde_bronze(engine, proyecto_temporal, tmp_path):

    entorno, raw = proyecto_temporal

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0
    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 0

    antes = consultar(engine, "SELECT numero_historia, fecha, edad, duracion_minutos "
                              "FROM hospital_registros ORDER BY 1, 2")

    # Se pierden Silver y los CSV originales: solo queda Bronze
    with engine.begin() as conexion:
        conexion.execute(text("DELETE FROM hospital_registros"))
    for archivo in raw.glob("*.csv"):
        archivo.unlink()

    vista_previa = ejecutar("src.reprocesar", entorno)
    assert vista_previa.returncode == 0
    assert consultar(engine, "SELECT count(*) FROM hospital_registros")[0][0] == 0

    resultado = subprocess.run(
        [sys.executable, "-m", "src.reprocesar", "--confirmar"],
        cwd=RAIZ, env={**os.environ, **entorno}, capture_output=True, text=True, timeout=300,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    # Mismos registros y mismos seudónimos (no se seudonimizan dos veces)
    despues = consultar(engine, "SELECT numero_historia, fecha, edad, duracion_minutos "
                                "FROM hospital_registros ORDER BY 1, 2")
    assert despues == antes

    # Bronze no se duplica y la ejecución queda auditada como reproceso
    assert len(list((tmp_path / "bronze").rglob("*.parquet"))) == 3
    assert consultar(engine, "SELECT orquestador, estado FROM etl_auditoria "
                             "ORDER BY id DESC LIMIT 1")[0] == ("reproceso", "EXITOSO")
    assert not list((tmp_path / "reproceso").glob("reproceso_*"))  # carpeta temporal borrada


def test_frescura_de_las_fuentes(engine, tmp_path):

    def con_frescura(config):
        config["frescura"] = {"max_horas": 48, "accion": "advertir",
                              "por_fuente": {"Hospital 3": 1}}

    entorno, _ = crear_proyecto(tmp_path, con_frescura)

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0
    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 0

    # Recién llegados: todas al día, sin advertencias
    assert consultar(engine, "SELECT estado, advertencias FROM etl_auditoria "
                             "ORDER BY id DESC LIMIT 1")[0] == ("EXITOSO", None)

    # Hospital 3 no envía nada nuevo desde hace 5 horas (su máximo es 1 h)
    with engine.begin() as conexion:
        conexion.execute(text(
            "UPDATE etl_archivos_procesados SET fecha_registro = now() - interval '5 hours' "
            "WHERE fuente = 'Hospital 3'"
        ))

    assert ejecutar("src.ejecutar_pipeline", entorno).returncode == 0
    estado, advertencias = consultar(
        engine, "SELECT estado, advertencias FROM etl_auditoria ORDER BY id DESC LIMIT 1"
    )[0]
    assert estado == "EXITOSO"
    assert advertencias == "Fuentes sin datos nuevos: Hospital 3: 5 h sin datos nuevos (máximo 1 h)"

    consulta = ejecutar("src.frescura", entorno)
    assert consulta.returncode == 1
    assert "DESACTUALIZADA" in consulta.stdout + consulta.stderr


def test_fuente_excel_de_punta_a_punta(engine, tmp_path):
    """Una fuente en Excel recorre todo: consolidación, Bronze, Silver y reproceso."""

    import pandas as pd

    def con_excel(config):
        # Hospital 3 llega como Excel (hoja "Cirugias") en lugar de CSV
        for fuente in config["fuentes"]:
            if fuente["nombre"] == "Hospital 3":
                fuente.update(tipo="excel", archivo="hospital_3.xlsx", hoja="Cirugias")

    entorno, raw = crear_proyecto(tmp_path, con_excel)
    datos = pd.read_csv(raw / "hospital_3.csv", dtype=str)
    with pd.ExcelWriter(raw / "hospital_3.xlsx") as escritor:
        pd.DataFrame({"nota": ["portada"]}).to_excel(escritor, sheet_name="Portada", index=False)
        datos.to_excel(escritor, sheet_name="Cirugias", index=False)
    (raw / "hospital_3.csv").unlink()

    reiniciar_base(engine)
    assert ejecutar("src.migrar").returncode == 0
    resultado = ejecutar("src.ejecutar_pipeline", entorno)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    por_hospital = dict(consultar(
        engine, "SELECT hospital_origen, count(*) FROM hospital_registros GROUP BY 1"
    ))
    assert por_hospital["Hospital 3"] == 4
    # Los ceros iniciales del Excel se conservan (mismo seudónimo que el CSV)
    assert seudonimo("003001") in {f[0] for f in consultar(
        engine, "SELECT numero_historia FROM hospital_registros")}
    assert any(p.name.startswith("hospital_3__") for p in (tmp_path / "bronze").rglob("*.parquet"))

    # Reproceso desde Bronze: el Excel vuelve como CSV y el resultado es idéntico
    antes = consultar(engine, "SELECT numero_historia, fecha, edad FROM hospital_registros "
                              "ORDER BY 1, 2")
    with engine.begin() as conexion:
        conexion.execute(text("DELETE FROM hospital_registros"))

    reproceso = subprocess.run(
        [sys.executable, "-m", "src.reprocesar", "--confirmar"],
        cwd=RAIZ, env={**os.environ, **entorno}, capture_output=True, text=True, timeout=300,
    )
    assert reproceso.returncode == 0, reproceso.stdout + reproceso.stderr
    assert consultar(engine, "SELECT numero_historia, fecha, edad FROM hospital_registros "
                             "ORDER BY 1, 2") == antes
