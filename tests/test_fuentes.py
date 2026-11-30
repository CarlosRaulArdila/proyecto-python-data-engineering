
import pandas as pd
import pytest

from src import extraccion
from src.fuentes import leer_tabla, nombre_aterrizaje, validar_fuente
from src.ingesta import archivos_no_configurados, descubrir_archivos

# ---------------------------------------------------------------
# Validación y lectura
# ---------------------------------------------------------------


def test_validacion_por_tipo():

    validar_fuente({"nombre": "A", "archivo": "a.csv"})
    validar_fuente({"nombre": "B", "tipo": "excel", "patron": "b_*.xlsx"})
    validar_fuente({"nombre": "C", "tipo": "google_sheets", "hoja_id": "1x"})
    validar_fuente({"nombre": "D", "tipo": "sharepoint", "sitio": "x.sharepoint.com/sites/s",
                    "ruta": "R/d.xlsx"})

    with pytest.raises(ValueError, match="tipo inválido"):
        validar_fuente({"nombre": "E", "tipo": "ftp"})
    with pytest.raises(ValueError, match="hoja_id"):
        validar_fuente({"nombre": "F", "tipo": "google_sheets"})
    with pytest.raises(ValueError, match="no use 'archivo'"):
        validar_fuente({"nombre": "G", "tipo": "google_sheets", "hoja_id": "1", "archivo": "g"})
    with pytest.raises(ValueError, match="solo se admiten"):
        validar_fuente({"nombre": "H", "tipo": "sharepoint", "sitio": "s", "ruta": "h.pdf"})


def test_nombre_de_aterrizaje():

    assert nombre_aterrizaje({"nombre": "Hospital 5", "tipo": "google_sheets",
                              "hoja_id": "1"}) == "Hospital_5.csv"
    assert nombre_aterrizaje({"nombre": "H 6", "tipo": "sharepoint", "sitio": "s",
                              "ruta": "a/Cirugías.XLSX"}) == "H_6.xlsx"


@pytest.fixture
def excel(tmp_path):
    ruta = tmp_path / "hospital_4.xlsx"
    with pd.ExcelWriter(ruta) as escritor:
        pd.DataFrame({"otra": [1]}).to_excel(escritor, sheet_name="Resumen", index=False)
        pd.DataFrame({"numero_historia": ["004001", "004002"], "edad": [45, None]}).to_excel(
            escritor, sheet_name="Cirugias", index=False
        )
    return ruta


def test_leer_excel_por_hoja_conserva_ceros_iniciales(excel):

    df = leer_tabla(excel, {"hoja": "Cirugias"})

    assert df["numero_historia"].tolist() == ["004001", "004002"]
    assert pd.isna(df["edad"].iloc[1])

    literal = leer_tabla(excel, {"hoja": "Cirugias"}, texto_literal=True)
    assert literal["edad"].tolist() == ["45", ""]


def test_descubrir_locales_y_remotas(tmp_path, excel):

    aterrizaje = tmp_path / "aterrizaje"
    aterrizaje.mkdir()
    (aterrizaje / "Hoja_5.csv").write_text("a\n1\n", encoding="utf-8")
    (tmp_path / "suelto.xlsx").write_bytes(excel.read_bytes())

    fuentes = [
        {"nombre": "Hospital 4", "tipo": "excel", "archivo": "hospital_4.xlsx"},
        {"nombre": "Hoja 5", "tipo": "google_sheets", "hoja_id": "1"},
    ]

    archivos = descubrir_archivos(fuentes, tmp_path, aterrizaje)

    assert [(a.fuente, a.ruta.name) for a in archivos] == [
        ("Hospital 4", "hospital_4.xlsx"), ("Hoja 5", "Hoja_5.csv")
    ]
    assert archivos_no_configurados(fuentes, tmp_path) == ["suelto.xlsx"]

    with pytest.raises(FileNotFoundError, match="extraer"):
        descubrir_archivos([{"nombre": "X", "tipo": "google_sheets", "hoja_id": "1"}],
                           tmp_path, aterrizaje)


# ---------------------------------------------------------------
# Conectores (HTTP simulado)
# ---------------------------------------------------------------


class Respuesta:
    def __init__(self, estado=200, json=None, contenido=b"", cabeceras=None):
        self.status_code, self._json, self.content = estado, json, contenido
        self.headers, self.text = cabeceras or {}, str(json or contenido)

    def json(self):
        return self._json


@pytest.fixture
def http(monkeypatch):
    """Simula requests.request: responde según el inicio de la URL y registra las llamadas."""

    rutas, llamadas = {}, []

    def request(metodo, url, **opciones):
        llamadas.append((metodo, url, opciones))
        for prefijo, respuestas in rutas.items():
            if url.startswith(prefijo):
                return respuestas.pop(0) if isinstance(respuestas, list) else respuestas
        raise AssertionError(f"URL inesperada: {url}")

    monkeypatch.setattr(extraccion.requests, "request", request)
    monkeypatch.setattr(extraccion.time, "sleep", lambda s: None)
    return rutas, llamadas


def test_google_sheets_a_csv(http, tmp_path):

    rutas, llamadas = http
    base = "https://sheets.googleapis.com/v4/spreadsheets/1AbC"
    rutas[f"{base}/values/"] = Respuesta(json={"values": [
        ["numero_historia", "edad", "especialidad"],
        ["005001", "45", "Cirugia"],
        ["005002", "30"],                          # la API omite celdas vacías al final
    ]})
    rutas[base] = Respuesta(json={"sheets": [{"properties": {"title": "Hoja 1"}}]})

    destino = tmp_path / "Hospital_5.csv"
    filas = extraccion.descargar_google_sheets(
        {"nombre": "Hospital 5", "hoja_id": "1AbC"}, destino, "tok"
    )

    assert filas == 2
    assert destino.read_text(encoding="utf-8").splitlines() == [
        "numero_historia,edad,especialidad", "005001,45,Cirugia", "005002,30,"
    ]
    assert llamadas[1][1].endswith("/values/Hoja%201")           # pestaña por defecto
    assert llamadas[1][2]["headers"]["Authorization"] == "Bearer tok"


def test_sharepoint_descarga_el_archivo(http, tmp_path):

    rutas, llamadas = http
    graph = "https://graph.microsoft.com/v1.0"
    rutas[f"{graph}/sites/contoso.sharepoint.com:/sites/clinica"] = Respuesta(json={"id": "S1"})
    rutas[f"{graph}/sites/S1/drives"] = Respuesta(json={"value": [
        {"name": "Documentos", "id": "D1"}, {"name": "Reportes", "id": "D2"}
    ]})
    rutas[f"{graph}/drives/D2/root:/"] = Respuesta(contenido=b"PK-excel")

    destino = tmp_path / "H6.xlsx"
    tamano = extraccion.descargar_sharepoint(
        {"nombre": "H6", "sitio": "https://contoso.sharepoint.com/sites/clinica",
         "biblioteca": "Reportes", "ruta": "/2026/cirugías.xlsx"},
        destino, "tok",
    )

    assert tamano == 8 and destino.read_bytes() == b"PK-excel"
    assert llamadas[-1][1] == f"{graph}/drives/D2/root:/2026/cirug%C3%ADas.xlsx:/content"


def test_sharepoint_biblioteca_inexistente(http, tmp_path):

    rutas, _ = http
    graph = "https://graph.microsoft.com/v1.0"
    rutas[f"{graph}/sites/c.sharepoint.com:/sites/x"] = Respuesta(json={"id": "S"})
    rutas[f"{graph}/sites/S/drives"] = Respuesta(json={"value": [{"name": "Documentos"}]})

    with pytest.raises(extraccion.ErrorDeExtraccion, match="Disponibles: Documentos"):
        extraccion.descargar_sharepoint(
            {"nombre": "H", "sitio": "c.sharepoint.com/sites/x", "biblioteca": "Otra",
             "ruta": "a.csv"}, tmp_path / "h.csv", "tok",
        )


def test_reintenta_ante_limite_de_cuota_y_falla_con_error_claro(http):

    rutas, llamadas = http
    rutas["https://api"] = [
        Respuesta(429, cabeceras={"Retry-After": "1"}),
        Respuesta(200, json={"ok": True}),
    ]
    assert extraccion.solicitar("GET", "https://api/x").json() == {"ok": True}
    assert len(llamadas) == 2

    rutas["https://api"] = Respuesta(403, json={"error": "sin permiso"})
    with pytest.raises(extraccion.ErrorDeExtraccion, match="HTTP 403"):
        extraccion.solicitar("GET", "https://api/y")


def test_token_microsoft(http, monkeypatch):

    rutas, llamadas = http
    for nombre, valor in [("TENANT_ID", "t"), ("CLIENT_ID", "c"), ("CLIENT_SECRET", "s")]:
        monkeypatch.setenv(f"ETL_SHAREPOINT_{nombre}", valor)
    rutas["https://login.microsoftonline.com/t/"] = Respuesta(json={"access_token": "AT"})

    assert extraccion.token_microsoft() == "AT"
    assert llamadas[0][2]["data"]["scope"] == "https://graph.microsoft.com/.default"

    monkeypatch.delenv("ETL_SHAREPOINT_CLIENT_SECRET")
    with pytest.raises(extraccion.ErrorDeExtraccion, match="CLIENT_SECRET"):
        extraccion.token_microsoft()


def test_credenciales_google(monkeypatch, tmp_path):

    monkeypatch.setenv("ETL_GOOGLE_SECRET_JSON", '{"type": "service_account"}')
    assert extraccion.credenciales_google() == {"type": "service_account"}

    monkeypatch.delenv("ETL_GOOGLE_SECRET_JSON")
    ruta = tmp_path / "sa.json"
    ruta.write_text('{"type": "x"}', encoding="utf-8")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(ruta))
    assert extraccion.credenciales_google() == {"type": "x"}

    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS")
    with pytest.raises(extraccion.ErrorDeExtraccion, match="ETL_GOOGLE_SECRET_JSON"):
        extraccion.credenciales_google()


def test_etapa_extraer(monkeypatch, tmp_path):

    descargas = []
    monkeypatch.setattr(extraccion, "token_google", lambda: "g")
    monkeypatch.setattr(extraccion, "token_microsoft", lambda: "m")
    monkeypatch.setattr(extraccion, "descargar_google_sheets",
                        lambda f, d, t: descargas.append((f["nombre"], d.name, t)) or 1)
    monkeypatch.setattr(extraccion, "descargar_sharepoint",
                        lambda f, d, t: descargas.append((f["nombre"], d.name, t)) or 1)

    config = {
        "pipeline": {"id": "p"},
        "rutas": {"aterrizaje": str(tmp_path)},
        "fuentes": [
            {"nombre": "Local", "archivo": "a.csv"},
            {"nombre": "Hoja", "tipo": "google_sheets", "hoja_id": "1"},
            {"nombre": "SP", "tipo": "sharepoint", "sitio": "s", "ruta": "x.csv"},
        ],
    }

    assert extraccion.extraer_fuentes({}, config) == {"fuentes_extraidas": 2}
    assert descargas == [("Hoja", "Hoja.csv", "g"), ("SP", "SP.csv", "m")]
    assert extraccion.extraer_fuentes({}, {"fuentes": [{"nombre": "L", "archivo": "a"}]}) == {}
