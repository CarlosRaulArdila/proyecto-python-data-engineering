
import pandas as pd
import pytest

from src import seudonimizacion as s
from src.esquema import construir_esquema
from src.reglas import construir_reglas

CLAVE = b"clave-de-prueba-solo-para-tests-0123456789"


def test_es_determinista_y_depende_de_la_clave():

    a = s.seudonimizar_valor("001001", CLAVE)

    assert a == s.seudonimizar_valor(" 001001 ", CLAVE)  # se normalizan los espacios
    assert a != s.seudonimizar_valor("001002", CLAVE)
    assert a != s.seudonimizar_valor("001001", b"otra-clave-distinta-de-32-caracteres!!")
    assert len(a) == 64 and s.es_seudonimo(a)
    assert "001001" not in a


def test_los_vacios_se_mantienen():

    assert s.seudonimizar_valor(None, CLAVE) is None
    assert pd.isna(s.seudonimizar_valor(float("nan"), CLAVE))
    assert s.seudonimizar_valor("  ", CLAVE) == "  "  # sigue siendo "vacío" para la limpieza


def test_seudonimizar_dataframe():

    df = pd.DataFrame({"id": ["1", None, "2"], "edad": ["30", "40", "50"]}, dtype="str")

    resultado = s.seudonimizar_dataframe(df, ["id"], CLAVE)

    assert resultado["id"].iloc[0] == s.seudonimizar_valor("1", CLAVE)
    assert pd.isna(resultado["id"].iloc[1])
    assert resultado["edad"].tolist() == ["30", "40", "50"]
    assert df["id"].iloc[0] == "1"  # el original no se modifica


def test_clave_desde_el_entorno(monkeypatch):

    monkeypatch.setenv("MI_CLAVE", "x" * 40)
    assert s.obtener_clave({"seudonimizacion": {"clave_env": "MI_CLAVE"}}) == b"x" * 40

    monkeypatch.setenv("MI_CLAVE", "corta")
    with pytest.raises(ValueError, match="al menos 32"):
        s.obtener_clave({"seudonimizacion": {"clave_env": "MI_CLAVE"}})

    monkeypatch.delenv("MI_CLAVE")
    with pytest.raises(ValueError, match="MI_CLAVE no está definida"):
        s.obtener_clave({"seudonimizacion": {"clave_env": "MI_CLAVE"}})


def columna(**extra):
    return {"columnas": [{"nombre": "id", "tipo": "texto", **extra}]}


def test_esquema_marca_las_columnas_seudonimizadas():

    assert construir_esquema(columna(seudonimizar=True)).seudonimizadas == ["id"]
    assert construir_esquema(columna()).seudonimizadas == []


def test_esquema_rechaza_configuraciones_incoherentes():

    with pytest.raises(ValueError, match="longitud_max debe ser al menos 64"):
        construir_esquema(columna(seudonimizar=True, longitud_max=20))

    with pytest.raises(ValueError, match="solo se admite en columnas de tipo texto"):
        construir_esquema({"columnas": [{"nombre": "n", "tipo": "entero", "seudonimizar": True}]})


def test_no_se_admiten_reglas_de_formato_sobre_columnas_seudonimizadas():

    esquema = construir_esquema(columna(seudonimizar=True))

    with pytest.raises(ValueError, match="se seudonimiza"):
        construir_reglas(
            [{"columna": "id", "tipo": "patron", "patron": "^[0-9]+$", "mensaje": "m"}], esquema
        )


def test_el_proyecto_seudonimiza_numero_historia():

    from src.configuracion import CONFIG
    from src.esquema import obtener_esquema

    assert obtener_esquema(CONFIG).seudonimizadas == ["numero_historia"]
