# ============================================================
# Imagen de Airflow 3 para orquestar el motor ETL
# ------------------------------------------------------------
# - Base oficial apache/airflow (incluye los proveedores docker,
#   postgres y fab con versiones validadas para 3.4.0).
# - postgresql-client-16: pg_dump/pg_restore para los respaldos.
# - Sin "apt-get upgrade": la imagen oficial ya viene parcheada y trae
#   repositorios de terceros (MariaDB) cuyos espejos pueden fallar.
# - gspread y oauth2client: dependencias de DAG anteriores al
#   motor (Google Sheets -> PostgreSQL). Las fuentes nuevas usan
#   el motor ETL (docs/fuentes.md), no estas librerías.
# ============================================================

ARG AIRFLOW_VERSION=3.4.0
FROM apache/airflow:${AIRFLOW_VERSION}-python3.12

ARG AIRFLOW_VERSION=3.4.0

USER root

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
    && install -d -m 0755 /usr/share/postgresql-common/pgdg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
        -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*

USER airflow

# "apache-airflow==" en la misma línea evita que pip cambie la versión de Airflow
RUN pip install --no-cache-dir \
    "apache-airflow==${AIRFLOW_VERSION}" \
    gspread==6.2.1 \
    oauth2client==4.1.3 \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-3.12.txt"
