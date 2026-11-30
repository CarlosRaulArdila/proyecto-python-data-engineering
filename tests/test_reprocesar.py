
from datetime import date

import pytest

from src import reprocesar as r
from src.seudonimizacion import seudonimizar_valor

CLAVE = b"clave-de-prueba-solo-para-tests-0123456789"


def objeto(fuente, fecha, nombre="a"):
    return r.ObjetoBronze(
        ruta=f"b/fuente={fuente}/fecha_ingesta={fecha}/{nombre}__{'0' * 16}.parquet",
        fuente=fuente, fecha=date.fromisoformat(fecha), huella="0" * 16,
    )


def test_seleccion_por_fuente_y_fechas():

    objetos = [
        objeto("Hospital_1", "2026-11-01"), objeto("Hospital_1", "2026-11-20"),
        objeto("Hospital_2", "2026-11-10"),
    ]

    assert len(r.seleccionar(objetos)) == 3
    assert [o.fuente for o in r.seleccionar(objetos, ["Hospital 2"])] == ["Hospital_2"]
    assert [str(o.fecha) for o in r.seleccionar(
        objetos, desde=date(2026, 11, 5), hasta=date(2026, 11, 15)
    )] == ["2026-11-10"]


def test_la_seleccion_ordena_por_fecha_para_quedarse_con_la_ultima_version():

    objetos = [objeto("F", "2026-11-20"), objeto("F", "2026-11-01")]

    assert [str(o.fecha) for o in r.seleccionar(objetos)] == ["2026-11-01", "2026-11-20"]


def test_patron_de_objeto():

    coincide = r.PATRON_OBJETO.search(
        "etl-bronze/hospital/fuente=Hospital_1/fecha_ingesta=2026-11-29/"
        "hospital_1__5c88cd5b7c9b2cbe.parquet"
    )
    assert coincide["fuente"] == "Hospital_1" and coincide["fecha"] == "2026-11-29"


def test_config_de_reproceso(tmp_path):

    config = {
        "rutas": {"raw": "data/raw", "processed": "data/processed",
                  "rejected": "data/rejected", "logs": "logs"},
        "ingesta": {"modo": "incremental"},
        "pipeline": {"tareas": [
            {"nombre": "consolidar", "modulo": "src.consolidar_datos", "funcion": "x"},
            {"nombre": "bronze", "modulo": "src.bronze", "funcion": "escribir_bronze"},
            {"nombre": "cargar", "modulo": "src.cargar_incremental", "funcion": "y"},
            {"nombre": "registrar", "modulo": "src.ingesta", "funcion": "registrar_ingesta"},
        ]},
    }

    nueva = r.config_de_reproceso(config, tmp_path)

    assert [t["nombre"] for t in nueva["pipeline"]["tareas"]] == ["consolidar", "cargar"]
    assert nueva["ingesta"]["modo"] == "completa"
    assert nueva["rutas"]["raw"] == str(tmp_path / "raw")
    assert config["ingesta"]["modo"] == "incremental"  # el original no cambia


def test_sin_bronze_no_se_puede_reprocesar():
    with pytest.raises(ValueError, match="bronze"):
        r.reprocesar(config={"pipeline": {}})


def test_un_seudonimo_no_se_vuelve_a_seudonimizar():

    seudonimo = seudonimizar_valor("001001", CLAVE)

    assert seudonimizar_valor(seudonimo, CLAVE) == seudonimo
