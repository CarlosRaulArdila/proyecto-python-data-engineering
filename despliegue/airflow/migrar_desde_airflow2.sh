#!/usr/bin/env bash
# ============================================================
# Migración de ~/airflow-docker (Airflow 2.10) a despliegue/airflow (Airflow 3.4)
# ------------------------------------------------------------
# Uso (en WSL, desde cualquier carpeta):
#   bash /mnt/c/.../proyecto_python_data_engineering/despliegue/airflow/migrar_desde_airflow2.sh
#
# Qué hace, en orden (se detiene ante el primer error):
#   1. Crea despliegue/airflow/.env a partir de ~/airflow-docker/.env
#      (mismas contraseñas y FERNET_KEY) + claves nuevas de Airflow 3.
#   2. Construye la imagen de Airflow 3.4 (antes de detener nada).
#   3. Respalda la base de metadatos de Airflow 2 (pg_dump).
#   4. Detiene Airflow 2 y el SeaweedFS suelto (los datos quedan en sus volúmenes).
#   5. Levanta Airflow 3: migra la base, conserva usuarios, Variables y Connections.
#   6. Verifica que los DAG del proyecto se cargaron.
# ============================================================

set -euo pipefail

VIEJO="${AIRFLOW_VIEJO:-$HOME/airflow-docker}"
NUEVO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROYECTO="$(cd "$NUEVO/../.." && pwd)"
FECHA="$(date +%Y-%m-%d_%H%M)"
RESPALDO="$HOME/respaldo_airflow2_metadatos_${FECHA}.sql"

paso() { printf '\n=== %s ===\n' "$*"; }

[ -f "$VIEJO/.env" ] || { echo "No existe $VIEJO/.env"; exit 1; }
[ -f "$VIEJO/secrets/seaweedfs_s3.json" ] || { echo "Falta $VIEJO/secrets/seaweedfs_s3.json"; exit 1; }

# ------------------------------------------------------------
paso "1/6 Configuración (.env)"
if [ -f "$NUEVO/.env" ]; then
  echo "Ya existe $NUEVO/.env: se conserva."
else
  nueva_clave() { python3 -c "import secrets; print(secrets.token_urlsafe(48))"; }
  {
    cat "$VIEJO/.env"
    echo ""
    echo "# --- Airflow 3 (generado por migrar_desde_airflow2.sh, $FECHA) ---"
    echo "AIRFLOW_JWT_SECRET=$(nueva_clave)"
    echo "AIRFLOW_API_SECRET_KEY=$(nueva_clave)"
    echo "ETL_PROJECT_PATH=$PROYECTO"
    echo "ETL_SECRETOS_DIR=$VIEJO/secrets"
    echo "ETL_DAGS_ADICIONALES=$VIEJO/dags"
    echo "AIRFLOW_LOGS_DIR=$VIEJO/logs"
    echo "DOCKER_GID=$(stat -c '%g' /var/run/docker.sock)"
    echo "ETL_REGISTRO_CONN_ID=registro_ghcr"
  } > "$NUEVO/.env"
  chmod 600 "$NUEVO/.env"
  echo "Creado $NUEVO/.env (permisos 600)."
fi

cd "$NUEVO"
docker compose config --quiet
echo "docker-compose.yaml válido."

# ------------------------------------------------------------
paso "2/6 Imagen de Airflow 3.4 (puede tardar varios minutos la primera vez)"
for intento in 1 2 3; do
  DOCKER_BUILDKIT=1 docker compose build && break
  [ "$intento" = 3 ] && { echo "No se pudo construir la imagen."; exit 1; }
  echo "Reintentando ($intento)..."; sleep 10
done

# ------------------------------------------------------------
paso "3/6 Respaldo de la base de metadatos de Airflow 2"
set -a; . "$VIEJO/.env"; set +a
(cd "$VIEJO" && docker compose exec -T postgres pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB") > "$RESPALDO"
grep -q "PostgreSQL database dump complete" "$RESPALDO" || { echo "Respaldo incompleto: $RESPALDO"; exit 1; }
chmod 600 "$RESPALDO"
echo "Respaldo: $RESPALDO ($(du -h "$RESPALDO" | cut -f1))"

# ------------------------------------------------------------
paso "4/6 Deteniendo Airflow 2 y el SeaweedFS suelto"
(cd "$VIEJO" && docker compose down)
docker rm -f seaweedfs >/dev/null 2>&1 && echo "Contenedor seaweedfs anterior eliminado (sus datos siguen en el volumen seaweedfs_datos)." || true

# ------------------------------------------------------------
paso "5/6 Levantando Airflow 3"
docker compose up -d
echo "Esperando a que el api-server responda..."
for _ in $(seq 1 40); do
  if curl -fs http://localhost:8080/api/v2/monitor/health >/dev/null 2>&1; then break; fi
  sleep 5
done
docker compose ps

# ------------------------------------------------------------
paso "6/6 Verificación"
sleep 20
docker compose exec -T scheduler airflow version
docker compose exec -T scheduler airflow dags list 2>/dev/null | grep -E "etl_pipeline" || {
  echo "Los DAG del proyecto aún no aparecen; revise: docker compose logs dag-processor"; }
docker compose exec -T scheduler airflow variables list 2>/dev/null | grep -c "ETL_" | xargs echo "Variables ETL_ conservadas:"
docker compose exec -T scheduler airflow connections list -o plain 2>/dev/null | grep -cE "hospital_dw_etl|registro_ghcr" | xargs echo "Connections del proyecto conservadas:"

cat <<FIN

Migración terminada. Interfaz: http://localhost:8080 (usuario admin, misma contraseña).

Vuelta atrás (solo si algo falló):
  cd "$NUEVO" && docker compose down
  cd "$VIEJO" && docker compose up -d postgres
  docker compose exec -T postgres psql -U "$POSTGRES_USER" -d postgres \\
      -c "DROP DATABASE $POSTGRES_DB WITH (FORCE)" -c "CREATE DATABASE $POSTGRES_DB"
  docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" < "$RESPALDO"
  docker compose up -d
FIN
