"""
DAG respaldo_bases_datos: respaldo diario del warehouse y de la base de Airflow.

    respaldar_warehouse ─┐
    respaldar_metadatos ─┴─> verificar_restauracion ─> aplicar_retencion

- Horario: todos los días a las 02:00 (America/Bogota), antes de los pipelines.
- Destino: /opt/airflow/respaldos (en el host, ETL_RESPALDOS_DIR del .env de
  despliegue/airflow; por defecto Documentos/respaldos_etl).
- Retención: RESPALDO_RETENCION_DIAS (14 por defecto), conservando siempre los 3
  más recientes de cada base.
- Si una tarea falla, llega la alerta de Airflow por correo (Variables ETL_SMTP_*).

La lógica está en etl_respaldos.py (probada sin Airflow).
"""

import os
import sys
from datetime import timedelta
from pathlib import Path

import pendulum
from airflow.sdk import dag, task

sys.path.insert(0, str(Path(__file__).parent))

import etl_respaldos as respaldos  # noqa: E402
from etl_alertas_airflow import alertar_fallo_de_airflow  # noqa: E402


@dag(
    dag_id="respaldo_bases_datos",
    description="Respaldo diario verificado del warehouse y de la base de Airflow",
    schedule="0 2 * * *",
    start_date=pendulum.datetime(2026, 1, 1, tz="America/Bogota"),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "data-engineering",
        "retries": 1,
        "retry_delay": timedelta(minutes=10),
        "on_failure_callback": alertar_fallo_de_airflow,
    },
    tags=["plataforma", "respaldos"],
)
def respaldo_bases_datos():

    @task
    def respaldar_warehouse() -> str:
        return str(respaldos.respaldar(respaldos.BaseDeDatos.desde_entorno("warehouse")))

    @task
    def respaldar_metadatos() -> str:
        return str(respaldos.respaldar(respaldos.BaseDeDatos.desde_entorno("metadatos")))

    @task
    def verificar_restauracion(respaldo_warehouse: str) -> dict:
        base = respaldos.BaseDeDatos.desde_entorno("warehouse")
        return respaldos.verificar_restauracion(base, Path(respaldo_warehouse))

    @task
    def aplicar_retencion() -> list[str]:
        return respaldos.aplicar_retencion(dias=int(os.getenv("RESPALDO_RETENCION_DIAS", "14")))

    warehouse = respaldar_warehouse()
    metadatos = respaldar_metadatos()
    verificacion = verificar_restauracion(warehouse)
    [verificacion, metadatos] >> aplicar_retencion()


respaldo_bases_datos()
