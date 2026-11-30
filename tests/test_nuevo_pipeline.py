"""Generador de pipelines (src/nuevo_pipeline.py)."""

import shutil
from pathlib import Path

import pytest
import yaml

from src import nuevo_pipeline as gen
from src.configuracion import BASE_DIR, cargar_configuracion
from src.esquema import obtener_esquema
from src.reglas import construir_reglas


@pytest.fixture()
def raiz(tmp_path: Path) -> Path:
    """Copia mínima del proyecto donde el generador puede escribir."""
    for carpeta in ("config", "plantillas", "transformaciones"):
        shutil.copytree(
            BASE_DIR / carpeta, tmp_path / carpeta,
            ignore=shutil.ignore_patterns("target", "dbt_packages", "logs"),
        )
    (tmp_path / "pipelines").mkdir()
    return tmp_path


def test_crear_produce_un_pipeline_valido(raiz: Path):

    carpeta = gen.crear("facturacion", raiz)

    config = cargar_configuracion(carpeta / "config.yaml")
    esquema = obtener_esquema(config)
    construir_reglas(config.get("reglas"), esquema)

    assert config["pipeline"]["id"] == "facturacion_etl_pipeline"
    assert config["base_datos"]["esquema"] == "facturacion"
    assert config["transformaciones"]["seleccion"] == "facturacion"
    assert config["migraciones"]["directorio"] == "pipelines/facturacion/migraciones"

    migraciones = sorted(p.name for p in (carpeta / "migraciones").glob("*.sql"))
    assert [m[:4] for m in migraciones] == ["V001", "V002", "V003", "V004", "V005", "V006"]
    assert (raiz / "data" / "facturacion" / "raw" / "origen_a_2026-01-05.csv").exists()
    assert "${" not in (carpeta / "README.md").read_text(encoding="utf-8")


def test_tabla_generada_desde_el_esquema(raiz: Path):

    carpeta = gen.crear("facturacion", raiz)
    sql = (carpeta / "migraciones" / "V005__crear_registros.sql").read_text(encoding="utf-8")

    assert "CREATE TABLE IF NOT EXISTS {{esquema}}.registros (" in sql
    assert "registro_id         VARCHAR(20) NOT NULL," in sql
    assert "descripcion         VARCHAR(200)," in sql          # opcional: admite NULL
    assert "valor               NUMERIC(18, 4) NOT NULL," in sql
    assert "CONSTRAINT uq_registros_clave_negocio UNIQUE (registro_id, origen)" in sql
    assert "ix_registros_fecha" in sql


def test_permisos_minimos_y_esquema_gold(raiz: Path):

    carpeta = gen.crear("facturacion", raiz, usuario="svc_etl")
    ruta = carpeta / "migraciones" / "V006__permisos_y_esquema_gold.sql"
    sql = ruta.read_text(encoding="utf-8")

    assert "CREATE SCHEMA IF NOT EXISTS gold_facturacion AUTHORIZATION svc_etl" in sql
    assert "DELETE" not in sql.replace("sin DELETE", "")
    assert "rolname = 'svc_etl'" in sql


def test_modelos_dbt_y_dbt_project(raiz: Path):

    gen.crear("facturacion", raiz)
    modelos = raiz / "transformaciones" / "models" / "facturacion"

    assert {p.name for p in modelos.iterdir()} == {
        "_fuentes.yml", "_modelos.yml", "stg_facturacion__registros.sql",
        "facturacion__fct_registros.sql", "facturacion__dim_fecha.sql",
    }
    yaml.safe_load((modelos / "_modelos.yml").read_text(encoding="utf-8"))

    dbt_project = raiz / "transformaciones" / "dbt_project.yml"
    proyecto = yaml.safe_load(dbt_project.read_text(encoding="utf-8"))
    assert proyecto["vars"]["esquema_facturacion"] == "facturacion"
    assert proyecto["models"]["etl_gold"]["facturacion"]["+schema"] == "gold_facturacion"
    assert proyecto["models"]["etl_gold"]["ventas"]["+schema"] == "gold_ventas"


def test_generar_reescribe_la_tabla_y_respeta_modelos_editados(raiz: Path):

    carpeta = gen.crear("facturacion", raiz)
    ruta = carpeta / "config.yaml"
    config = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    config["base_datos"]["tabla_destino"] = "facturas"
    config["esquema"]["columnas"].append(
        {"nombre": "documento", "tipo": "texto", "seudonimizar": True, "obligatoria": False}
    )
    ruta.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")

    editado = raiz / "transformaciones" / "models" / "facturacion" / "_fuentes.yml"
    editado.write_text("# editado a mano\n", encoding="utf-8")

    gen.generar("facturacion", raiz)

    migraciones = carpeta / "migraciones"
    assert not (migraciones / "V005__crear_registros.sql").exists()
    sql = (migraciones / "V005__crear_facturas.sql").read_text(encoding="utf-8")
    assert "documento" in sql and "CHAR(64)" in sql        # seudónimo HMAC
    assert editado.read_text(encoding="utf-8") == "# editado a mano\n"

    # dbt_project.yml no se duplica
    texto = (raiz / "transformaciones" / "dbt_project.yml").read_text(encoding="utf-8")
    assert texto.count("esquema_facturacion") == 1


def test_clave_de_negocio_inexistente(raiz: Path):

    carpeta = gen.crear("facturacion", raiz)
    ruta = carpeta / "config.yaml"
    config = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    config["pipeline"]["clave_negocio"] = ["no_existe"]
    ruta.write_text(yaml.safe_dump(config), encoding="utf-8")

    with pytest.raises(gen.ErrorGenerador, match="no_existe"):
        gen.generar("facturacion", raiz)


@pytest.mark.parametrize("nombre", ["Facturacion", "fa", "1abc", "con-guion", "ventas", "public"])
def test_nombres_invalidos(raiz: Path, nombre: str):

    with pytest.raises(gen.ErrorGenerador):
        gen.crear(nombre, raiz)


def test_no_pisa_un_pipeline_existente(raiz: Path):

    gen.crear("facturacion", raiz)
    with pytest.raises(gen.ErrorGenerador, match="Ya existe"):
        gen.crear("facturacion", raiz)


def test_esquema_distinto_al_nombre(raiz: Path):

    carpeta = gen.crear("facturacion", raiz, esquema="finanzas")
    config = yaml.safe_load((carpeta / "config.yaml").read_text(encoding="utf-8"))
    assert config["base_datos"]["esquema"] == "finanzas"


def test_cli(raiz: Path, monkeypatch, capsys):

    monkeypatch.setattr(gen, "BASE_DIR", raiz)
    monkeypatch.setattr(gen, "carpeta_pipeline", lambda n, r=raiz: r / "pipelines" / n)
    assert gen.main(["crear", "Mal"]) == 1
    assert "Nombre inválido" in capsys.readouterr().err
