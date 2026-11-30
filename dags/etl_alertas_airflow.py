"""
Alerta de fallo de Airflow, compartida por todos los DAG del proyecto.

Avisa por correo cuando una tarea falla por un motivo que el pipeline no pudo
reportar (imagen inexistente, contenedor que no arranca, tiempo agotado, un
respaldo que falla...). Usa las Variables de Airflow ETL_SMTP_* y
ETL_ALERTA_DESTINATARIOS. Nunca lanza excepciones.
"""

import logging
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from etl_fabrica_config import es_fallo_reportado_por_el_pipeline  # noqa: E402

try:  # Airflow 3
    from airflow.sdk import Variable

    _DEFECTO = "default"
except ImportError:  # pragma: no cover - Airflow 2 (compatibilidad durante la migración)
    from airflow.models import Variable

    _DEFECTO = "default_var"

logger = logging.getLogger(__name__)


def leer_variable(clave: str, defecto=None):
    """Variable.get con valor por defecto, igual en Airflow 2 y 3."""
    return Variable.get(clave, **{_DEFECTO: defecto})


def alertar_fallo_de_airflow(context) -> None:
    """
    Callback de fallo: avisa por correo cuando una tarea falla por un motivo
    que el pipeline no pudo reportar (imagen inexistente, contenedor que no
    arranca, tiempo agotado, migraciones...). Nunca lanza excepciones.
    """

    try:
        tarea = context["task_instance"]
        excepcion = context.get("exception")

        if es_fallo_reportado_por_el_pipeline(tarea.task_id, excepcion):
            return

        host = leer_variable("ETL_SMTP_HOST")
        usuario = leer_variable("ETL_SMTP_USUARIO")
        clave = leer_variable("ETL_SMTP_PASSWORD")
        destinatarios = leer_variable("ETL_ALERTA_DESTINATARIOS", "")
        puerto = int(leer_variable("ETL_SMTP_PUERTO", "587"))

        if not (host and usuario and clave and destinatarios):
            logger.warning("Variables ETL_SMTP_* no configuradas: no se envía la alerta.")
            return

        mensaje = EmailMessage()
        mensaje["Subject"] = f"[ETL] FALLO EN AIRFLOW - {tarea.dag_id}.{tarea.task_id}"
        mensaje["From"] = usuario
        mensaje["To"] = destinatarios
        mensaje.set_content(
            "La tarea falló antes de que el pipeline pudiera registrar su resultado.\n\n"
            f"DAG:       {tarea.dag_id}\n"
            f"Tarea:     {tarea.task_id}\n"
            f"Ejecución: {context.get('run_id')}\n"
            f"Intento:   {tarea.try_number}\n"
            f"Error:     {excepcion}\n\n"
            f"Log: {tarea.log_url}\n"
        )

        with smtplib.SMTP(host, puerto, timeout=15) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(usuario, clave)
            smtp.send_message(mensaje)

    except Exception:
        logger.exception("No se pudo enviar la alerta de fallo de Airflow")
