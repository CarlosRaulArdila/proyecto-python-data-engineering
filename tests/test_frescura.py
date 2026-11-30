
from datetime import UTC, datetime, timedelta

import pytest

from src import frescura

AHORA = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
SECCION = {"max_horas": 48, "accion": "advertir", "por_fuente": {"Lenta": 168}}


def test_validacion_de_la_seccion():

    assert frescura.validar_config_frescura(None) is None
    assert frescura.validar_config_frescura({"max_horas": 24})["accion"] == "advertir"

    with pytest.raises(ValueError, match="max_horas"):
        frescura.validar_config_frescura({"max_horas": 0})
    with pytest.raises(ValueError, match="accion"):
        frescura.validar_config_frescura({"max_horas": 1, "accion": "ignorar"})
    with pytest.raises(ValueError, match="por_fuente"):
        frescura.validar_config_frescura({"max_horas": 1, "por_fuente": {"A": -1}})


def test_evaluar_por_fuente_con_umbral_propio_y_fuente_sin_datos():

    ultimos = {
        "Al dia": AHORA - timedelta(hours=10),
        "Atrasada": AHORA - timedelta(hours=60),
        "Lenta": AHORA - timedelta(hours=60),   # su umbral es 168 h
    }

    estados = {
        e["fuente"]: e for e in frescura.evaluar(
            ["Al dia", "Atrasada", "Lenta", "Nueva"], ultimos, SECCION, AHORA
        )
    }

    assert not estados["Al dia"]["desactualizada"]
    assert estados["Atrasada"]["desactualizada"]
    assert round(estados["Atrasada"]["horas_sin_datos_nuevos"]) == 60
    assert not estados["Lenta"]["desactualizada"]
    assert estados["Nueva"]["desactualizada"]  # nunca envió datos
    assert "nunca ha enviado" in frescura.describir(estados["Nueva"])
    assert "60 h sin datos nuevos (máximo 48 h)" in frescura.describir(estados["Atrasada"])


@pytest.fixture
def estados_simulados(monkeypatch):
    resultado = {}

    def fijar(estados, accion="advertir"):
        monkeypatch.setitem(frescura.CONFIG, "frescura", {"max_horas": 48, "accion": accion})
        monkeypatch.setattr(frescura, "estado_frescura", lambda config: estados)

    resultado["fijar"] = fijar
    return resultado


def estado(fuente, horas, umbral=48):
    return {
        "fuente": fuente, "ultimo_dato_nuevo": AHORA - timedelta(hours=horas),
        "horas_sin_datos_nuevos": horas, "umbral_horas": umbral, "desactualizada": horas > umbral,
    }


def test_advertir_agrega_una_advertencia_a_la_ejecucion(estados_simulados):

    estados_simulados["fijar"]([estado("A", 10), estado("B", 72)])
    contexto = {"advertencias": []}

    assert frescura.evaluar_frescura(contexto) == {"fuentes_desactualizadas": 1}
    assert contexto["advertencias"] == [
        "Fuentes sin datos nuevos: B: 72 h sin datos nuevos (máximo 48 h)"
    ]


def test_fallar_detiene_la_ejecucion(estados_simulados):

    estados_simulados["fijar"]([estado("B", 72)], accion="fallar")

    with pytest.raises(frescura.FuenteDesactualizada, match="B: 72 h"):
        frescura.evaluar_frescura({})


def test_todo_al_dia(estados_simulados):

    estados_simulados["fijar"]([estado("A", 1)])
    contexto = {"advertencias": []}

    assert frescura.evaluar_frescura(contexto) == {"fuentes_desactualizadas": 0}
    assert contexto["advertencias"] == []
