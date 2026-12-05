"""Catálogos de valores (src/catalogos.py): unificar escrituras de un mismo valor."""

from datetime import date

import pandas as pd
import pytest

from src import catalogos as cat
from src.esquema import construir_esquema

LISTA = ["María Jesús Puy", "Alex García-Faura", "Silvia Agramunt", " Ángel García",
         "Ferrán García ", "Giulio Timillero", "Michaela Benigna", "Marta Moragón"]


def test_clave_ignora_mayusculas_tildes_espacios_y_signos():
    assert cat.clave("  MARÍA  jesús puy ") == cat.clave("Maria Jesus Puy") == "maria jesus puy"
    assert cat.clave("Alex García-Faura") == cat.clave("alex garcia faura")
    assert cat.limpiar_valor("  Ferrán   García ") == "Ferrán García"


def test_aplicar_corrige_variantes_y_respeta_vacios():
    mapa = {cat.clave(v): cat.limpiar_valor(v) for v in LISTA}
    serie = pd.Series(["MARIA JESUS PUY", "sílvia agramunt", "Ferrán García ", None,
                       "angel garcia", "Nuevo Cirujano"])
    resultado = cat.aplicar(serie, mapa)
    assert resultado.isna().tolist() == [False, False, False, True, False, False]
    assert resultado.dropna().tolist() == [
        "María Jesús Puy", "Silvia Agramunt", "Ferrán García", "Ángel García", "Nuevo Cirujano",
    ]


def test_aprende_la_primera_escritura_por_fecha():
    candidatos = [
        ("SILVIA ROMERO", pd.Timestamp(2026, 3, 1)),
        ("Silvia Romero", pd.Timestamp(2025, 1, 10)),   # la más antigua
        ("silvia romero", None),
        ("María Jesús Puy", pd.Timestamp(2020, 1, 1)),  # ya conocido
        (None, None),
    ]
    nuevos = cat.aprender(candidatos, {cat.clave("María Jesús Puy"): "María Jesús Puy"})
    assert nuevos == {"silvia romero": ("Silvia Romero", None)}


def test_sin_fecha_aprende_la_primera_que_aparece():
    nuevos = cat.aprender([("Dr. NUEVO", None), ("dr nuevo", None)], {})
    assert nuevos["dr nuevo"][0] == "Dr. NUEVO"


@pytest.mark.parametrize(("escrito", "sugerencia"), [
    ("Guilio Timillero", "Giulio Timillero"),   # letras cambiadas
    ("M. Benigna", "Michaela Benigna"),         # inicial
    ("Moragon", "Marta Moragón"),               # solo el apellido
    ("Silvia Romero", None),                    # otra persona: sin sugerencia
])
def test_sugerencias_para_revisar(escrito, sugerencia):
    mapa = {cat.clave(v): cat.limpiar_valor(v) for v in LISTA}
    assert cat.parecido(cat.clave(escrito), mapa) == sugerencia


def _config(catalogos, catalogo_columna="cirujanos"):
    return {
        "catalogos": catalogos,
        "esquema": {"columnas": [
            {"nombre": "cirujano", "tipo": "texto", "catalogo": catalogo_columna},
        ]},
    }


def test_validar_config():
    seccion = {"valores": LISTA, "sinonimos": {"Guilio Timillero": "Giulio Timillero"}}
    assert set(cat.validar_config_catalogos(_config({"cirujanos": seccion}))) == {"cirujanos"}

    with pytest.raises(ValueError, match="mismo valor escrito de dos formas"):
        cat.validar_config_catalogos(_config({"cirujanos": {"valores": ["Ana Gil", "ANA GIL"]}}))
    with pytest.raises(ValueError, match="no está definido"):
        cat.validar_config_catalogos(_config({}, "cirujanos"))
    with pytest.raises(ValueError, match="claves desconocidas"):
        cat.validar_config_catalogos(_config({"cirujanos": {"lista": []}}))


def test_entradas_de_configuracion_incluyen_sinonimos():
    correcto = "Giulio Timillero"
    entradas = cat.entradas_de_configuracion(
        "cirujanos", {"valores": [correcto], "sinonimos": {"Guilio Timillero": correcto}}
    )
    assert entradas == {"giulio timillero": correcto, "guilio timillero": correcto}


def test_catalogo_solo_en_columnas_de_texto():
    with pytest.raises(ValueError, match="tipo texto"):
        construir_esquema({"columnas": [{"nombre": "x", "tipo": "entero", "catalogo": "c"}]})


def test_aprender_con_fechas_de_la_base():
    # min(fecha) de PostgreSQL llega como datetime.date
    nuevos = cat.aprender([("Nuevo B", date(2024, 5, 1)), ("NUEVO b", date(2023, 1, 1))], {})
    assert nuevos["nuevo b"][0] == "NUEVO b"
