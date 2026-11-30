
from types import SimpleNamespace

import pytest

from src import transformar


def test_seleccion_configurada():

    assert transformar.seleccion_configurada({"transformaciones": {"seleccion": "x"}}) == "x"
    assert transformar.seleccion_configurada({}) is None

    with pytest.raises(ValueError, match="seleccion"):
        transformar.seleccion_configurada({"transformaciones": {"otra": 1}})


def test_configs_del_proyecto():

    from src.configuracion import CONFIG

    assert transformar.seleccion_configurada(CONFIG) == "hospital"


def test_argumentos_dbt():

    argumentos = transformar.argumentos_dbt("ventas")

    assert argumentos[:3] == ["build", "--select", "ventas"]
    assert str(transformar.DIRECTORIO_DBT) in argumentos
    assert "--full-refresh" not in argumentos
    assert transformar.argumentos_dbt("ventas", completo=True)[-1] == "--full-refresh"


def nodo(nombre, estado):
    return SimpleNamespace(node=SimpleNamespace(name=nombre), status=estado)


@pytest.fixture
def dbt_simulado(monkeypatch):
    import dbt.cli.main

    resultado = {}

    class Runner:
        def invoke(self, argumentos):
            resultado["argumentos"] = argumentos
            return resultado["respuesta"]

    monkeypatch.setattr(dbt.cli.main, "dbtRunner", Runner)
    return resultado


def test_ejecucion_exitosa(dbt_simulado):

    dbt_simulado["respuesta"] = SimpleNamespace(
        success=True, exception=None, result=[nodo("a", "success"), nodo("t", "pass")]
    )

    assert transformar.ejecutar_transformaciones("hospital") == {"success": 1, "pass": 1}
    assert dbt_simulado["argumentos"][2] == "hospital"


def test_falla_de_prueba_de_datos(dbt_simulado):

    dbt_simulado["respuesta"] = SimpleNamespace(
        success=False, exception=None,
        result=[nodo("modelo", "success"), nodo("unique_clave", "fail")],
    )

    with pytest.raises(RuntimeError, match="unique_clave"):
        transformar.ejecutar_transformaciones("hospital")


def test_dbt_no_puede_ejecutarse(dbt_simulado):

    dbt_simulado["respuesta"] = SimpleNamespace(
        success=False, exception=Exception("perfil inválido"), result=None
    )

    with pytest.raises(RuntimeError, match="perfil inválido"):
        transformar.ejecutar_transformaciones("hospital")


def test_main_sin_seccion(monkeypatch):

    monkeypatch.setattr(transformar, "seleccion_configurada", lambda: None)
    monkeypatch.setattr("src.registro_logs.configurar_logging", lambda: None)

    assert transformar.main([]) == 0


def test_destino_del_catalogo(tmp_path):

    config = {"transformaciones": {"catalogo": str(tmp_path)}}

    assert transformar.destino_catalogo("ventas", config) == tmp_path / "ventas.html"
    assert transformar.destino_catalogo("x", {"transformaciones": {"catalogo": False}}) is None
    assert transformar.destino_catalogo("x", {}).name == "x.html"  # por defecto data/catalogo
