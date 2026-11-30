
import pyarrow.parquet as pq
import pytest

from src import bronze
from src.seudonimizacion import seudonimizar_valor
from tests.conftest import CLAVE_DE_PRUEBA

HUELLA = "ab" * 32


def config_base(ruta, columnas=None):
    return {
        "bronze": {"ruta": str(ruta)},
        "esquema": {"columnas": columnas or [
            {"nombre": "numero_historia", "tipo": "texto", "seudonimizar": True},
            {"nombre": "edad", "tipo": "entero"},
        ]},
        "orquestacion": {"zona_horaria": "America/Bogota"},
    }


@pytest.fixture
def origen(tmp_path, monkeypatch):
    csv = tmp_path / "Hospital 1.csv"
    csv.write_text("numero_historia,edad,extra\n001001,45,x\n001002,,y\n", encoding="utf-8")

    manifiesto = {"run_id": "r-1", "archivos": [
        {"fuente": "Hospital 1", "ruta": str(csv), "nombre_archivo": csv.name,
         "hash_sha256": HUELLA},
    ]}
    monkeypatch.setattr("src.ingesta.leer_manifiesto", lambda: manifiesto)
    return manifiesto


def archivos_parquet(raiz):
    return sorted(raiz.rglob("*.parquet"))


def test_escribe_una_copia_fiel_particionada(tmp_path, origen):

    destino = tmp_path / "bronze"

    assert bronze.escribir_bronze({"run_id": "r-1"}, config_base(destino)) == {"archivos_bronze": 1}

    (archivo,) = archivos_parquet(destino)
    relativa = archivo.relative_to(destino).as_posix()
    assert relativa.startswith("fuente=Hospital_1/fecha_ingesta=")
    assert relativa.endswith(f"Hospital_1__{HUELLA[:16]}.parquet")

    tabla = pq.read_table(archivo).to_pylist()
    assert tabla[0]["extra"] == "x"              # conserva columnas fuera del esquema
    assert tabla[1]["edad"] == ""                # los vacíos quedan tal como llegaron
    assert tabla[0]["_hash_sha256"] == HUELLA and tabla[0]["_run_id"] == "r-1"
    assert [fila["_fila"] for fila in tabla] == [1, 2]
    # Los datos personales tampoco quedan en claro en Bronze
    assert tabla[0]["numero_historia"] == seudonimizar_valor("001001", CLAVE_DE_PRUEBA.encode())


def test_cada_archivo_se_guarda_una_sola_vez(tmp_path, origen):

    destino = tmp_path / "bronze"
    bronze.escribir_bronze({}, config_base(destino))

    assert bronze.escribir_bronze({}, config_base(destino)) == {"archivos_bronze": 0}
    assert len(archivos_parquet(destino)) == 1


def test_sin_seccion_no_hace_nada(origen):
    assert bronze.escribir_bronze({}, {"esquema": {"columnas": []}}) == {}


def test_sin_archivos_nuevos(tmp_path, monkeypatch):
    monkeypatch.setattr("src.ingesta.leer_manifiesto", lambda: {"archivos": []})
    assert bronze.escribir_bronze({}, config_base(tmp_path)) == {"archivos_bronze": 0}


def test_s3_exige_credenciales(monkeypatch):

    monkeypatch.delenv("ETL_S3_ACCESS_KEY", raising=False)
    monkeypatch.delenv("ETL_S3_SECRET_KEY", raising=False)

    with pytest.raises(ValueError, match="ETL_S3_ACCESS_KEY"):
        bronze.sistema_de_archivos("s3://etl-bronze/x")


def test_s3_con_endpoint_compatible(monkeypatch):

    monkeypatch.setenv("ETL_S3_ACCESS_KEY", "a")
    monkeypatch.setenv("ETL_S3_SECRET_KEY", "b")
    monkeypatch.setenv("ETL_S3_ENDPOINT", "http://seaweedfs:8333")

    fs, base = bronze.sistema_de_archivos("s3://etl-bronze/hospital/")

    assert type(fs).__name__ == "S3FileSystem"
    assert base == "etl-bronze/hospital"


def test_seccion_sin_ruta():
    with pytest.raises(ValueError, match="bronze.ruta"):
        bronze.configuracion_bronze({"bronze": {"compresion": "zstd"}})


def test_nombre_seguro():
    assert bronze.nombre_seguro("Tienda Norte (2)") == "Tienda_Norte_2"
    assert bronze.nombre_seguro("  ") == "sin_nombre"


def test_carga_inicial_con_todos(tmp_path):

    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "a.csv").write_text("numero_historia,edad\n1,2\n", encoding="utf-8")
    (raw / "otro.csv").write_text("x\n1\n", encoding="utf-8")  # no configurado: se ignora

    config = config_base(tmp_path / "bronze")
    config["rutas"] = {"raw": str(raw)}
    config["fuentes"] = [{"archivo": "a.csv", "nombre": "Fuente A"}]

    assert bronze.escribir_bronze({}, config, todos=True) == {"archivos_bronze": 1}
    assert bronze.escribir_bronze({}, config, todos=True) == {"archivos_bronze": 0}
    (archivo,) = archivos_parquet(tmp_path / "bronze")
    assert "fuente=Fuente_A" in archivo.as_posix()
