"""Encabezados alternativos (alias), columnas que pueden faltar, formatos de fecha y
exclusión de columnas personales en la descarga."""

from datetime import UTC, date, datetime

import pandas as pd
import pytest

from src.esquema import construir_esquema, normalizar_encabezado
from src.extraccion import columnas_excluidas
from src.fuentes import validar_fuente
from src.reglas import validar_dataframe

ESQUEMA = construir_esquema({"columnas": [
    {"nombre": "registro_id", "tipo": "texto", "alias": ["ID"]},
    {"nombre": "clinica", "tipo": "texto", "alias": ["Clínica", "Centro"]},
    {"nombre": "fecha", "tipo": "fecha", "alias": ["Fecha", "Fecha y Hora"],
     "formato": ["%d/%m/%Y", "%d/%m/%Y %H:%M"]},
    {"nombre": "incidencia_clinica", "tipo": "booleano",
     "alias": ["Incidencias en Clínica*"]},
    {"nombre": "peso", "tipo": "entero", "obligatoria": False, "puede_faltar": True},
    {"nombre": "origen", "tipo": "texto", "derivada": True},
]})


def test_normalizar_encabezado():
    assert normalizar_encabezado("  Técnica  Anestésica   2 ") == "tecnica anestesica 2"


def test_alias_de_dos_plantillas_distintas():

    anio_2025 = pd.DataFrame({
        "ID": ["1"], "Centro": ["Norte"], "Fecha": ["05/03/2025"],
        "Incidencias en Clínica (Quirófano, Reanimación)": ["NO"], "Observaciones": ["x"],
    })
    anio_2026 = pd.DataFrame({
        "ID": ["1_2026"], "CLÍNICA": ["Sur"], "Fecha y Hora": ["05/03/2026 08:30"],
        "Incidencias en Clinica (Quiro)": ["SI"], "Peso": ["70"],
    })

    a = ESQUEMA.ajustar_columnas_fuente(anio_2025, "2025")
    b = ESQUEMA.ajustar_columnas_fuente(anio_2026, "2026")

    assert list(a.columns) == list(b.columns) == [
        "registro_id", "clinica", "fecha", "incidencia_clinica", "peso"
    ]
    assert a["peso"].isna().all()          # 2025 no trae peso: queda vacío
    assert b.loc[0, "clinica"] == "Sur"


def test_falta_una_columna_que_no_puede_faltar():
    with pytest.raises(ValueError, match="clinica"):
        ESQUEMA.ajustar_columnas_fuente(
            pd.DataFrame({"ID": ["1"], "Fecha": ["01/01/2025"], "Incidencias en Clínica": ["NO"]}),
            "x",
        )


def test_alias_ambiguo():
    with pytest.raises(ValueError, match="varios encabezados"):
        ESQUEMA.ajustar_columnas_fuente(
            pd.DataFrame({"ID": ["1"], "Clínica": ["a"], "Centro": ["b"], "Fecha": ["01/01/2025"],
                          "Incidencias en Clínica": ["NO"]}),
            "x",
        )


def test_puede_faltar_exige_no_obligatoria():
    with pytest.raises(ValueError, match="obligatoria: false"):
        construir_esquema(
            {"columnas": [{"nombre": "peso", "tipo": "entero", "puede_faltar": True}]}
        )


def test_formato_solo_en_fechas():
    with pytest.raises(ValueError, match="formato"):
        construir_esquema({"columnas": [{"nombre": "x", "tipo": "texto", "formato": "%d"}]})


def test_fecha_dia_mes_y_con_hora():

    serie = pd.Series(["05/03/2025", "05/03/2026 08:30", "31/02/2025", "2025-13-01", None])
    fechas = ESQUEMA.columna("fecha").a_fecha(serie)

    assert fechas[0] == pd.Timestamp(2025, 3, 5)   # 5 de marzo, no 3 de mayo
    assert fechas[1].date() == date(2026, 3, 5)
    assert fechas[2:].isna().all()


def test_validacion_rechaza_fechas_y_booleanos_invalidos():

    df = pd.DataFrame({
        "registro_id": ["1", "2", "3"],
        "clinica": ["a", "a", "a"],
        "fecha": ["05/03/2025", "2025/03/05", "06/03/2025"],
        "incidencia_clinica": ["SI", "NO", "QUIZÁ"],
        "peso": [None, "70", None],
        "origen": ["x", "x", "x"],
    })
    validos, rechazados = validar_dataframe(df, ESQUEMA, [])

    assert list(validos["registro_id"]) == ["1"]
    motivos = dict(zip(rechazados["registro_id"], rechazados["errores_validacion"], strict=True))
    assert "inválida" in motivos["2"]
    assert "no es sí/no" in motivos["3"]

    convertidos = ESQUEMA.convertir_tipos(validos)
    assert convertidos.loc[0, "fecha"] == date(2025, 3, 5)
    assert bool(convertidos.loc[0, "incidencia_clinica"]) is True


def test_columnas_excluidas_en_la_descarga():
    encabezados = ["ID", "Nombre del Paciente", "Teléfono", "Edad del Paciente"]
    assert columnas_excluidas(encabezados, ["nombre del paciente", "TELEFONO"]) == {1, 2}
    assert columnas_excluidas(encabezados, ["Nombre*"]) == {1}


def test_excluir_columnas_solo_en_google_sheets():
    validar_fuente({"nombre": "g", "tipo": "google_sheets", "hoja_id": "x",
                    "excluir_columnas": ["Teléfono"]})
    with pytest.raises(ValueError, match="google_sheets"):
        validar_fuente({"nombre": "c", "archivo": "a.csv", "excluir_columnas": ["Teléfono"]})


def test_bronze_seudonimiza_el_encabezado_alias(tmp_path):

    from src.bronze import tabla_bronze

    esquema = construir_esquema({"columnas": [
        {"nombre": "numero_historia", "tipo": "texto", "seudonimizar": True,
         "alias": ["Número Historia"]},
    ]})
    archivo = tmp_path / "datos.csv"
    archivo.write_text("Número Historia,Otra\n123456,x\n", encoding="utf-8")

    tabla = tabla_bronze(
        archivo, "fuente", "a" * 64, "run", datetime(2026, 1, 1, tzinfo=UTC),
        esquema.seudonimizadas, b"clave-de-prueba-suficientemente-larga!!",
        mapa_encabezados=esquema.mapa_encabezados,
    )
    valor = tabla.column("Número Historia").to_pylist()[0]
    assert valor != "123456" and len(valor) == 64


def test_frescura_no_vigila_fuentes_historicas():

    from src.frescura import evaluar, validar_config_frescura

    seccion = validar_config_frescura({"max_horas": 48, "por_fuente": {"Datos 2023": False}})
    estados = evaluar(["Datos 2023", "Datos 2026"], {}, seccion)
    assert [e["fuente"] for e in estados] == ["Datos 2026"]

    with pytest.raises(ValueError, match="false"):
        validar_config_frescura({"max_horas": 48, "por_fuente": {"x": True}})


def test_anio_mal_digitado_se_rechaza_sin_detener_el_pipeline():

    serie = pd.Series(["11/03/0204", "11/03/2024", "01/01/9999", "05/03/2026 08:30"])
    fechas = ESQUEMA.columna("fecha").a_fecha(serie)
    assert fechas.isna().tolist() == [True, False, True, False]

    sin_formato = construir_esquema({"columnas": [{"nombre": "f", "tipo": "fecha"}]})
    fechas = sin_formato.columna("f").a_fecha(pd.Series(["0204-03-11", "2024-03-11"]))
    assert fechas.isna().tolist() == [True, False]

    df = pd.DataFrame({
        "registro_id": ["1", "2"], "clinica": ["a", "a"], "fecha": ["11/03/0204", "11/03/2024"],
        "incidencia_clinica": ["NO", "NO"], "peso": [None, None], "origen": ["x", "x"],
    })
    validos, rechazados = validar_dataframe(df, ESQUEMA, [])
    assert list(validos["registro_id"]) == ["2"]
    assert "fecha inválida" in rechazados["errores_validacion"].iloc[0].lower()
