"""
La versión del motor debe ser la misma en todos los archivos que la declaran.
El workflow de publicación (.github/workflows/publicar.yml) exige además que
el tag de git (vX.Y.Z) coincida con ella.
"""

import re
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]


def leer(ruta: str) -> str:
    return (RAIZ / ruta).read_text(encoding="utf-8")


def version_del_proyecto() -> str:
    return yaml.safe_load(leer("config/config.yaml"))["proyecto"]["version"]


def test_formato_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", version_del_proyecto())


def test_la_version_coincide_en_todos_los_archivos():

    version = version_del_proyecto()

    declaradas = {
        "dags/etl_fabrica_config.py": re.search(
            r'^VERSION_MOTOR = "([^"]+)"', leer("dags/etl_fabrica_config.py"), re.M
        ).group(1),
        "Dockerfile": re.search(r"^ARG ETL_VERSION=(\S+)", leer("Dockerfile"), re.M).group(1),
        "docker-compose.yml": re.search(
            r"image: hospital-etl:\$\{ETL_IMAGE_TAG:-([^}]+)\}", leer("docker-compose.yml")
        ).group(1),
    }

    assert declaradas == dict.fromkeys(declaradas, version)


def test_el_changelog_documenta_la_version():
    assert f"## [{version_del_proyecto()}]" in leer("CHANGELOG.md")
