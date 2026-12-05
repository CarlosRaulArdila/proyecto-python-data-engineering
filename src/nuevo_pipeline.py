"""
Generador de pipelines: crea un pipeline nuevo listo para ejecutar.

    python -m src.nuevo_pipeline crear facturacion
    python -m src.nuevo_pipeline generar facturacion     # tras editar el esquema

`crear` produce, a partir de plantillas/pipeline/:

    pipelines/<nombre>/
    ├── config.yaml                  # comentado, con un esquema de ejemplo
    ├── README.md                    # pasos siguientes
    ├── datos_ejemplo/               # un CSV de ejemplo (también se copia a data/<nombre>/raw)
    └── migraciones/
        ├── V001..V004               # tablas de control, rechazos y vistas (genéricas)
        ├── V005__crear_<tabla>.sql  # tabla Silver GENERADA desde el esquema
        └── V006__permisos.sql       # permisos de etl_service y esquema Gold
    transformaciones/models/<nombre>/   # fuente, staging, hechos y dim_fecha (dbt)

El esquema de config.yaml es la única fuente de verdad: `generar` vuelve a escribir
V005, V006 y los modelos dbt que aún no existan. Una migración ya aplicada nunca se
edita: si V005 ya está en la base, los cambios van en una migración nueva.

La fábrica de DAG detecta el config.yaml y crea el DAG <nombre>_etl_pipeline.
"""

import argparse
import re
import shutil
import sys
from pathlib import Path
from string import Template

import yaml

from src.configuracion import BASE_DIR

PLANTILLAS = BASE_DIR / "plantillas" / "pipeline"
PATRON_NOMBRE = re.compile(r"^[a-z][a-z0-9_]{2,30}$")
NOMBRES_RESERVADOS = {"public", "hospital", "ventas", "gold", "pg_catalog", "information_schema"}

TIPOS_SQL = {
    "entero": "INTEGER",
    "decimal": "NUMERIC(18, 4)",
    "fecha": "DATE",
    "booleano": "BOOLEAN",
}
CASTS_DBT = {"entero": "int", "decimal": "numeric(18, 4)", "fecha": "date", "booleano": "boolean"}

DATOS_EJEMPLO = """registro_id,fecha,descripcion,cantidad,valor
R-0001,2026-01-05,Primer registro,10,125.50
R-0002,2026-01-05,,3,40.00
R-0003,2026-01-06,Registro con descripción,7,99.99
R-0004,2026-01-07,Valor negativo (se rechaza),2,-15.00
R-0005,2026-01-07,Otro registro,1,10.00
"""


class ErrorGenerador(ValueError):
    """Nombre inválido, pipeline existente o configuración inconsistente."""


# ---------------------------------------------------------------
# Rutas
# ---------------------------------------------------------------

def carpeta_pipeline(nombre: str, raiz: Path = BASE_DIR) -> Path:
    return raiz / "pipelines" / nombre


def carpeta_dbt(nombre: str, raiz: Path = BASE_DIR) -> Path:
    return raiz / "transformaciones" / "models" / nombre


def validar_nombre(nombre: str, raiz: Path = BASE_DIR) -> None:
    if not PATRON_NOMBRE.match(nombre):
        raise ErrorGenerador(
            f"Nombre inválido: {nombre!r}. Use minúsculas, números y guion bajo "
            "(3 a 31 caracteres, empezando por una letra), p. ej. 'facturacion'."
        )
    if nombre in NOMBRES_RESERVADOS:
        raise ErrorGenerador(f"'{nombre}' está reservado; elija otro nombre.")
    if carpeta_pipeline(nombre, raiz).exists():
        raise ErrorGenerador(f"Ya existe pipelines/{nombre}.")
    if carpeta_dbt(nombre, raiz).exists():
        raise ErrorGenerador(f"Ya existen modelos dbt en transformaciones/models/{nombre}.")


def leer_config(nombre: str, raiz: Path = BASE_DIR) -> dict:
    ruta = carpeta_pipeline(nombre, raiz) / "config.yaml"
    if not ruta.exists():
        raise ErrorGenerador(f"No existe {ruta}. Cree el pipeline con: crear {nombre}")
    return yaml.safe_load(ruta.read_text(encoding="utf-8"))


# ---------------------------------------------------------------
# Tabla Silver (V005) y permisos (V006)
# ---------------------------------------------------------------

def tipo_sql(columna) -> str:
    if columna.tipo == "texto":
        if columna.seudonimizar:  # se guarda el seudónimo HMAC-SHA256 (64 hex)
            return "CHAR(64)"
        return f"VARCHAR({columna.longitud_max})" if columna.longitud_max else "TEXT"
    return TIPOS_SQL[columna.tipo]


def migracion_tabla(config: dict) -> str:
    """DDL de la tabla destino a partir del esquema, la clave de negocio y la base."""

    from src.esquema import construir_esquema

    esquema = construir_esquema(config["esquema"])
    tabla = config["base_datos"]["tabla_destino"]
    actualizacion = config["base_datos"].get("columna_actualizacion", "fecha_actualizacion")
    clave = config["pipeline"]["clave_negocio"]
    faltan = [c for c in clave if c not in esquema.nombres]
    if faltan:
        raise ErrorGenerador(f"clave_negocio usa columnas que no están en el esquema: {faltan}")

    extras = ["fecha_creacion", actualizacion]
    ancho = max(len(n) for n in [*esquema.nombres, *extras])
    definiciones = [f"{'id'.ljust(ancho)} BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"]
    for columna in esquema.columnas:
        nulo = " NOT NULL" if (columna.obligatoria or columna.derivada) else ""
        definiciones.append(f"{columna.nombre.ljust(ancho)} {tipo_sql(columna)}{nulo}")
    for extra in extras:
        definiciones.append(f"{extra.ljust(ancho)} TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP")
    definiciones.append(f"CONSTRAINT uq_{tabla}_clave_negocio UNIQUE ({', '.join(clave)})")

    indices = "".join(
        f"\nCREATE INDEX IF NOT EXISTS ix_{tabla}_{c}\n    ON {{{{esquema}}}}.{tabla} ({c});\n"
        for c in esquema.de_tipo("fecha")
    )

    return (
        "-- ============================================================\n"
        f"-- V005 - Tabla de destino: {tabla}\n"
        "-- ------------------------------------------------------------\n"
        "-- GENERADA por python -m src.nuevo_pipeline desde el esquema de\n"
        "-- config.yaml. Si ya se aplicó, no la edite: los cambios van en\n"
        "-- una migración nueva (V007__...).\n"
        "-- ============================================================\n\n"
        f"CREATE TABLE IF NOT EXISTS {{{{esquema}}}}.{tabla} (\n"
        + ",\n".join(f"    {d}" for d in definiciones)
        + "\n);\n"
        + indices
    )


def migracion_permisos(config: dict, usuario: str, nombre: str) -> str:
    """Permisos mínimos del usuario de servicio y su esquema Gold (si el rol existe)."""

    tabla = config["base_datos"]["tabla_destino"]
    vistas = ", ".join(
        f"{{{{esquema}}}}.{v}" for v in
        ("vw_etl_salud", "vw_etl_ejecuciones", "vw_etl_calidad_diaria",
         "vw_etl_rechazos_resumen", "vw_etl_rechazos_pendientes", "vw_etl_linaje",
         "vw_etl_catalogo_revision")
    )
    ordenes = [
        "GRANT USAGE ON SCHEMA {{esquema}} TO %(u)s",
        f"GRANT SELECT, INSERT, UPDATE ON {{{{esquema}}}}.{tabla} TO %(u)s",
        "GRANT SELECT, INSERT, UPDATE ON {{esquema}}.etl_auditoria TO %(u)s",
        "GRANT SELECT, INSERT ON {{esquema}}.etl_archivos_procesados TO %(u)s",
        "GRANT SELECT ON {{esquema}}.etl_migraciones TO %(u)s",
        "GRANT SELECT, INSERT, UPDATE ON {{esquema}}.etl_catalogo_valores TO %(u)s",
        "GRANT SELECT, INSERT ON {{esquema}}.etl_rechazos TO %(u)s",
        f"GRANT SELECT ON {vistas} TO %(u)s",
        f"CREATE SCHEMA IF NOT EXISTS gold_{nombre} AUTHORIZATION %(u)s",
    ]
    cuerpo = "\n".join(f"        EXECUTE '{o % {'u': usuario}}';" for o in ordenes)

    return (
        "-- ============================================================\n"
        "-- V006 - Permisos del usuario de servicio y esquema Gold\n"
        "-- ------------------------------------------------------------\n"
        f"-- GENERADA. {usuario} recibe solo lo necesario (sin DELETE ni DDL\n"
        f"-- fuera de gold_{nombre}, que le pertenece para que dbt cree tablas).\n"
        "-- Si el rol no existe (p. ej. en pruebas), no se hace nada.\n"
        "-- ============================================================\n\n"
        "DO $$\n"
        "BEGIN\n"
        f"    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{usuario}') THEN\n"
        f"{cuerpo}\n"
        "    ELSE\n"
        f"        RAISE NOTICE 'El rol {usuario} no existe: se omiten los permisos';\n"
        "    END IF;\n"
        "END\n"
        "$$;\n"
    )


# ---------------------------------------------------------------
# Modelos dbt (Gold)
# ---------------------------------------------------------------

def modelos_dbt(config: dict, nombre: str) -> dict[str, str]:
    """Archivos de transformaciones/models/<nombre>/ generados desde el esquema."""

    from src.esquema import construir_esquema

    esquema = construir_esquema(config["esquema"])
    tabla = config["base_datos"]["tabla_destino"]
    actualizacion = config["base_datos"].get("columna_actualizacion", "fecha_actualizacion")
    clave = config["pipeline"]["clave_negocio"]
    fechas = esquema.de_tipo("fecha")
    fuente = f"source('silver_{nombre}', '{tabla}')"

    columnas_stg = ",\n".join(
        f"    {c.nombre}::{CASTS_DBT[c.tipo]} as {c.nombre}" if c.tipo in CASTS_DBT
        else f"    {c.nombre}"
        for c in esquema.columnas
    )
    archivos = {
        "_fuentes.yml": (
            "version: 2\n\nsources:\n"
            f"  - name: silver_{nombre}\n"
            f"    description: \"Capa Silver del pipeline {nombre} "
            f"(pipelines/{nombre}/config.yaml).\"\n"
            f"    schema: \"{{{{ var('esquema_{nombre}') }}}}\"\n"
            "    tables:\n"
            f"      - name: {tabla}\n"
            f"        description: \"Registros validados. Clave de negocio: {', '.join(clave)}.\"\n"
        ),
        f"stg_{nombre}__{tabla}.sql": (
            "{{ config(materialized='ephemeral') }}\n\n"
            f"select\n{columnas_stg},\n    {actualizacion}\n"
            f"from {{{{ {fuente} }}}}\n"
        ),
    }

    seleccion = [f"    {{{{ clave_sustituta({clave!r}) }}}} as {tabla}_key"]
    if fechas:
        seleccion.append(f"    to_char({fechas[0]}, 'YYYYMMDD')::int as fecha_key")
    seleccion += [f"    {c.nombre}" for c in esquema.columnas] + [f"    {actualizacion}"]

    archivos[f"{nombre}__fct_{tabla}.sql"] = (
        "{{\n    config(\n"
        f"        materialized='incremental',\n        unique_key='{tabla}_key',\n"
        "        incremental_strategy='delete+insert',\n"
        "        on_schema_change='append_new_columns'\n    )\n}}\n\n"
        "-- Punto de partida generado desde el esquema: agregue aquí claves hacia\n"
        "-- dimensiones y medidas calculadas (ver models/ventas como ejemplo).\n"
        "select\n" + ",\n".join(seleccion) + "\n"
        f"from {{{{ ref('stg_{nombre}__{tabla}') }}}}\n\n"
        "{% if is_incremental() %}\n"
        f"where {actualizacion} > (\n"
        f"    select coalesce(max({actualizacion}), '1900-01-01'::timestamptz)"
        " from {{ this }}\n"
        ")\n{% endif %}\n"
    )

    pruebas_fct = [
        f"      - name: {tabla}_key\n"
        "        description: '{{ doc(\"clave_sustituta\") }}"
        f" Clave natural: {', '.join(clave)}.'\n"
        "        tests: [unique, not_null]",
    ]
    modelos = [f"  - name: {nombre}__fct_{tabla}\n"
               f"    description: \"Hechos del pipeline {nombre}: "
               "un registro por clave de negocio.\"\n"
               "    columns:\n" + "\n".join(pruebas_fct)]

    if fechas:
        archivos[f"{nombre}__dim_fecha.sql"] = (
            f"{{{{ dimension_fecha({fuente}, '{fechas[0]}') }}}}\n"
        )
        modelos[0] += (
            "\n      - name: fecha_key\n"
            "        description: '{{ doc(\"fecha_key\") }}'\n"
            "        tests:\n"
            "          - relationships: "
            f"{{arguments: {{to: ref('{nombre}__dim_fecha'), field: fecha_key}}}}"
        )
        modelos.append(
            f"  - name: {nombre}__dim_fecha\n"
            "    description: '{{ doc(\"dim_fecha\") }}'\n"
            "    columns:\n"
            "      - name: fecha_key\n"
            "        description: '{{ doc(\"fecha_key\") }}'\n"
            "        tests: [unique, not_null]"
        )

    archivos["_modelos.yml"] = "version: 2\n\nmodels:\n" + "\n\n".join(modelos) + "\n"
    return archivos


def registrar_en_dbt_project(nombre: str, esquema_bd: str, raiz: Path = BASE_DIR) -> bool:
    """Agrega la variable de esquema y el esquema Gold del dominio en dbt_project.yml."""

    ruta = raiz / "transformaciones" / "dbt_project.yml"
    lineas = ruta.read_text(encoding="utf-8").splitlines()

    if any(linea.strip() == f"{nombre}:" for linea in lineas):
        return False

    # vars: justo después de "vars:"
    i = next(i for i, linea in enumerate(lineas) if linea.strip() == "vars:")
    lineas.insert(i + 1, f'  esquema_{nombre}: "{esquema_bd}"')

    # models.etl_gold.<nombre>: al final del bloque de modelos (antes de la sección siguiente)
    j = next(i for i, linea in enumerate(lineas) if linea.strip() == "models:")
    fin = next(
        (k for k in range(j + 1, len(lineas)) if lineas[k] and not lineas[k].startswith(" ")),
        len(lineas),
    )
    while fin > j and not lineas[fin - 1].strip():
        fin -= 1
    lineas[fin:fin] = [f"    {nombre}:", f"      +schema: gold_{nombre}"]

    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return True


# ---------------------------------------------------------------
# Comandos
# ---------------------------------------------------------------

def generar(nombre: str, raiz: Path = BASE_DIR, usuario: str = "etl_service") -> list[Path]:
    """(Re)genera V005, V006 y los modelos dbt que falten, desde el config.yaml."""

    config = leer_config(nombre, raiz)
    tabla = config["base_datos"]["tabla_destino"]
    migraciones = carpeta_pipeline(nombre, raiz) / "migraciones"
    escritos = []

    for viejo in migraciones.glob("V005__*.sql"):
        viejo.unlink()

    destino = migraciones / f"V005__crear_{tabla}.sql"
    destino.write_text(migracion_tabla(config), encoding="utf-8")
    escritos.append(destino)

    destino = migraciones / "V006__permisos_y_esquema_gold.sql"
    destino.write_text(migracion_permisos(config, usuario, nombre), encoding="utf-8")
    escritos.append(destino)

    carpeta = carpeta_dbt(nombre, raiz)
    carpeta.mkdir(parents=True, exist_ok=True)
    for archivo, contenido in modelos_dbt(config, nombre).items():
        destino = carpeta / archivo
        if not destino.exists():  # nunca pisa modelos ya editados
            destino.write_text(contenido, encoding="utf-8")
            escritos.append(destino)

    registrar_en_dbt_project(nombre, config["base_datos"]["esquema"], raiz)
    return escritos


def crear(
    nombre: str, raiz: Path = BASE_DIR, usuario: str = "etl_service", esquema: str | None = None
) -> Path:
    """Crea pipelines/<nombre> completo (config, migraciones, datos, dbt) y lo devuelve."""

    validar_nombre(nombre, raiz)
    esquema = esquema or nombre
    if not PATRON_NOMBRE.match(esquema) or esquema in NOMBRES_RESERVADOS:
        raise ErrorGenerador(f"Esquema de base de datos inválido o reservado: {esquema!r}")

    principal = yaml.safe_load((raiz / "config" / "config.yaml").read_text(encoding="utf-8"))
    orquestacion = principal.get("orquestacion", {})
    valores = {
        "nombre": nombre,
        "esquema": esquema,
        "zona_horaria": orquestacion.get("zona_horaria", "UTC"),
        "conexion_airflow": orquestacion.get("conexion_airflow", "warehouse_etl"),
    }

    carpeta = carpeta_pipeline(nombre, raiz)
    (carpeta / "migraciones").mkdir(parents=True)
    plantilla = (PLANTILLAS / "config.yaml.plantilla").read_text(encoding="utf-8")
    (carpeta / "config.yaml").write_text(Template(plantilla).substitute(valores), encoding="utf-8")

    for sql in sorted((PLANTILLAS / "migraciones").glob("V00*.sql")):
        shutil.copyfile(sql, carpeta / "migraciones" / sql.name)

    (carpeta / "datos_ejemplo").mkdir()
    ejemplo = "origen_a_2026-01-05.csv"
    (carpeta / "datos_ejemplo" / ejemplo).write_text(DATOS_EJEMPLO, encoding="utf-8")
    raw = raiz / "data" / nombre / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(carpeta / "datos_ejemplo" / ejemplo, raw / ejemplo)

    (carpeta / "README.md").write_text(
        Template((PLANTILLAS / "README.md.plantilla").read_text(encoding="utf-8"))
        .substitute({**valores, "usuario": usuario}),
        encoding="utf-8",
    )

    generar(nombre, raiz, usuario)
    return carpeta


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generador de pipelines del motor ETL.")
    comandos = parser.add_subparsers(dest="comando", required=True)

    p_crear = comandos.add_parser("crear", help="Crea pipelines/<nombre> completo")
    p_crear.add_argument("nombre")
    p_crear.add_argument("--esquema", help="Esquema de PostgreSQL (por defecto, el nombre)")
    p_crear.add_argument("--usuario-servicio", default="etl_service")

    p_generar = comandos.add_parser("generar", help="Regenera tabla, permisos y modelos dbt")
    p_generar.add_argument("nombre")
    p_generar.add_argument("--usuario-servicio", default="etl_service")

    args = parser.parse_args(argumentos)

    try:
        if args.comando == "crear":
            carpeta = crear(args.nombre, usuario=args.usuario_servicio, esquema=args.esquema)
            print(f"Pipeline creado en {carpeta}")
            print(f"Siga los pasos de {carpeta / 'README.md'}")
        else:
            for ruta in generar(args.nombre, usuario=args.usuario_servicio):
                print(f"Generado: {ruta.relative_to(BASE_DIR)}")
        return 0
    except (ErrorGenerador, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
