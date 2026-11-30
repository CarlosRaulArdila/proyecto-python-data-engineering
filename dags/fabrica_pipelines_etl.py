"""
Fábrica de DAG: crea un DAG de Airflow por cada pipeline del proyecto.

- Descubre config/config.yaml y pipelines/<nombre>/config.yaml (montados
  en el scheduler en ETL_CONFIGS_DIR, por defecto /opt/airflow/proyecto_etl).
- Cada DAG ejecuta, con la imagen del motor ETL:
      aplicar_migraciones  >>  ejecutar_pipeline_etl  [>>  transformar_gold]
  (transformar_gold solo si el config.yaml tiene la sección `transformaciones`)
- Horario, zona horaria, reintentos y conexión se leen de la sección
  `orquestacion` de cada config.yaml (ver etl_fabrica_config.py).

Para agregar un pipeline nuevo no hay que escribir ningún DAG: basta con
crear pipelines/<nombre>/config.yaml y reconstruir la imagen ETL.

Variables de entorno del scheduler (opcionales):
    ETL_CONFIGS_DIR     Carpeta con config/ y pipelines/ (montada en solo lectura)
    ETL_PROJECT_PATH    Ruta del proyecto en el host Docker (para montar data/ y logs/)
    ETL_IMAGE           Imagen completa del motor ETL (reemplaza a la del registro)
    ETL_REGISTRO_CONN_ID  Connection de Airflow (tipo Docker) para un registro privado
    ETL_DOCKER_NETWORK  Red Docker compartida con el warehouse

Variable de Airflow para la imagen (opcional):
    ETL_IMAGEN_REPOSITORIO  p. ej. ghcr.io/<dueño>/hospital-etl. Sin ella se usa la
                            imagen local hospital-etl. La etiqueta siempre es la
                            versión del código (VERSION_MOTOR): actualizar dags/
                            actualiza la imagen, que Docker descarga si no la tiene.

Variables de Airflow para las alertas (opcionales; si no existen, no hay correo):
    ETL_SMTP_HOST, ETL_SMTP_PUERTO, ETL_SMTP_USUARIO, ETL_SMTP_PASSWORD,
    ETL_ALERTA_DESTINATARIOS
"""

import logging
import os
import sys
from datetime import timedelta
from pathlib import Path

import pendulum
from airflow.providers.docker.operators.docker import DockerOperator
from docker.types import Mount

try:  # Airflow 3: DAG viene del Task SDK
    from airflow.sdk import DAG
except ImportError:  # pragma: no cover - Airflow 2 (compatibilidad durante la migración)
    from airflow import DAG

# El scheduler solo añade al sys.path la carpeta raíz de DAG; este archivo
# está en una subcarpeta, así que se añade la suya para importar el módulo vecino.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from etl_alertas_airflow import alertar_fallo_de_airflow  # noqa: E402
from etl_fabrica_config import (  # noqa: E402
    VERSION_MOTOR,
    EspecificacionDag,
    especificaciones,
)

logger = logging.getLogger(__name__)

RAIZ_CONFIGS = Path(os.getenv("ETL_CONFIGS_DIR", "/opt/airflow/proyecto_etl"))
PROJECT_PATH = os.getenv(
    "ETL_PROJECT_PATH",
    "/mnt/c/Users/User/Documents/proyecto_python_data_engineering",
)
# La imagen es un campo con plantilla del DockerOperator: el repositorio sale de una
# Variable de Airflow y la etiqueta, de la versión del código (inmutable).
IMAGEN_ETL = os.getenv("ETL_IMAGE") or (
    "{{ var.value.get('ETL_IMAGEN_REPOSITORIO', 'hospital-etl') }}:" + VERSION_MOTOR
)
REGISTRO_CONN_ID = os.getenv("ETL_REGISTRO_CONN_ID") or None
DOCKER_NETWORK = os.getenv("ETL_DOCKER_NETWORK", "airflow-docker_default")

# Secretos de correo desde Variables de Airflow (con valor por defecto vacío:
# si no están definidas, el pipeline simplemente omite el canal de correo).
ENTORNO_ALERTAS = {
    "ETL_SMTP_HOST": "{{ var.value.get('ETL_SMTP_HOST', '') }}",
    "ETL_SMTP_PUERTO": "{{ var.value.get('ETL_SMTP_PUERTO', '587') }}",
    "ETL_SMTP_USUARIO": "{{ var.value.get('ETL_SMTP_USUARIO', '') }}",
    "ETL_SMTP_CLAVE": "{{ var.value.get('ETL_SMTP_PASSWORD', '') }}",
    "ETL_ALERTA_DESTINATARIOS": "{{ var.value.get('ETL_ALERTA_DESTINATARIOS', '') }}",
    # Clave HMAC de seudonimización (el nombre contiene "secret": Airflow la oculta)
    "ETL_SEUDONIMIZACION_SECRET": "{{ var.value.get('ETL_SEUDONIMIZACION_SECRET', '') }}",
    # Capa Bronze en almacenamiento S3 compatible (SeaweedFS)
    "ETL_S3_ENDPOINT": "{{ var.value.get('ETL_S3_ENDPOINT', '') }}",
    "ETL_S3_ACCESS_KEY": "{{ var.value.get('ETL_S3_ACCESS_KEY', '') }}",
    "ETL_S3_SECRET_KEY": "{{ var.value.get('ETL_S3_SECRET_KEY', '') }}",
    # Fuentes remotas (src/extraccion.py). Vacías si el pipeline no las usa.
    "ETL_GOOGLE_SECRET_JSON": "{{ var.value.get('ETL_GOOGLE_SECRET_JSON', '') }}",
    "ETL_SHAREPOINT_TENANT_ID": "{{ var.value.get('ETL_SHAREPOINT_TENANT_ID', '') }}",
    "ETL_SHAREPOINT_CLIENT_ID": "{{ var.value.get('ETL_SHAREPOINT_CLIENT_ID', '') }}",
    "ETL_SHAREPOINT_CLIENT_SECRET": "{{ var.value.get('ETL_SHAREPOINT_CLIENT_SECRET', '') }}",
}




def crear_dag(spec: EspecificacionDag) -> DAG:
    entorno = {
        "DB_HOST": f"{{{{ conn.{spec.conexion_airflow}.host }}}}",
        "DB_PORT": f"{{{{ conn.{spec.conexion_airflow}.port }}}}",
        "DB_NAME": f"{{{{ conn.{spec.conexion_airflow}.schema }}}}",
        "DB_USER": f"{{{{ conn.{spec.conexion_airflow}.login }}}}",
        "DB_PASSWORD": f"{{{{ conn.{spec.conexion_airflow}.password }}}}",
        "ETL_CONFIG_PATH": spec.ruta_config,
        "ETL_ORCHESTRATOR": "airflow",
        "ETL_PIPELINE_VERSION": VERSION_MOTOR,
        "ETL_ENVIRONMENT": spec.ambiente,
        **ENTORNO_ALERTAS,
    }

    # data/ y logs/ completos (lectura y escritura); las carpetas raw, solo lectura
    montajes = [
        Mount(source=f"{PROJECT_PATH}/data", target="/app/data", type="bind"),
        Mount(source=f"{PROJECT_PATH}/logs", target="/app/logs", type="bind"),
    ] + [
        Mount(source=f"{PROJECT_PATH}/{raw}", target=f"/app/{raw}", type="bind", read_only=True)
        for raw in spec.rutas_raw
    ]

    comunes = {
        "image": IMAGEN_ETL,
        "docker_url": "unix://var/run/docker.sock",
        "docker_conn_id": REGISTRO_CONN_ID,  # solo para registros privados
        "network_mode": DOCKER_NETWORK,
        "auto_remove": "success",
        "mount_tmp_dir": False,
        "force_pull": False,
        "environment": entorno,
    }

    with DAG(
        dag_id=spec.dag_id,
        description=spec.descripcion,
        start_date=pendulum.datetime(2026, 11, 26, tz=spec.zona_horaria),
        schedule=spec.horario,
        catchup=False,
        max_active_runs=1,
        default_args={
            "owner": "data-engineering",
            "on_failure_callback": alertar_fallo_de_airflow,
        },
        tags=["etl", "fabrica", *spec.etiquetas],
        doc_md=f"Generado por la fábrica desde `{spec.ruta_config}`.",
    ) as dag:
        aplicar_migraciones = DockerOperator(
            task_id="aplicar_migraciones",
            command=["python", "-m", "src.migrar"],
            retries=spec.reintentos_migraciones,
            retry_delay=timedelta(minutes=spec.minutos_entre_reintentos),
            execution_timeout=timedelta(minutes=5),
            **comunes,
        )

        # Sin reintentos automáticos: un FALLIDO del pipeline ya quedó auditado y
        # alertado, y en modo incremental los archivos se reintentan en la
        # siguiente ejecución programada.
        ejecutar_pipeline = DockerOperator(
            task_id="ejecutar_pipeline_etl",
            command=["python", "-m", "src.ejecutar_pipeline"],
            retries=0,
            mounts=montajes,
            execution_timeout=timedelta(minutes=spec.tiempo_maximo_minutos),
            **comunes,
        )

        aplicar_migraciones >> ejecutar_pipeline

        if spec.transformaciones:
            # Capa Gold (dbt). Solo corre si la carga terminó bien; si falla,
            # la carga Silver ya está hecha y no se repite. Monta data/ (catálogo
            # en data/catalogo/) y logs/ (log de dbt junto al del pipeline).
            transformar_gold = DockerOperator(
                task_id="transformar_gold",
                command=["python", "-m", "src.transformar"],
                retries=1,
                mounts=montajes,
                retry_delay=timedelta(minutes=spec.minutos_entre_reintentos),
                execution_timeout=timedelta(minutes=spec.tiempo_maximo_minutos),
                **comunes,
            )
            ejecutar_pipeline >> transformar_gold

    return dag


ESPECIFICACIONES, ERRORES = especificaciones(RAIZ_CONFIGS)

for _error in ERRORES:
    logger.error("Pipeline omitido por configuración inválida: %s", _error)

for _spec in ESPECIFICACIONES:
    globals()[_spec.dag_id] = crear_dag(_spec)
