# Respaldos

## 1. Qué se respalda y cuándo

El DAG `respaldo_bases_datos` corre todos los días a las **02:00** (America/Bogota):

```
respaldar_warehouse ─┐
respaldar_metadatos ─┴─> verificar_restauracion ─> aplicar_retencion
```

| Respaldo | Contiene | Archivo |
|---|---|---|
| warehouse | Silver, Gold, auditoría, rechazos, linaje, migraciones (`hospital_dw`) | `warehouse__AAAAMMDDTHHMMSSZ.dump` |
| metadatos | Airflow: Variables y Connections (cifradas con la FERNET_KEY), usuarios, historial | `metadatos__AAAAMMDDTHHMMSSZ.dump` |

- Formato `pg_dump -Fc` (comprimido) y un `.sha256` por archivo.
- **Verificación real**: cada respaldo del warehouse se restaura en una base temporal y
  se comparan las filas de cada tabla con el original. Si falta una tabla o la
  restauración falla, el DAG falla y llega la alerta por correo.
- **Retención**: se borran los de más de `RESPALDO_RETENCION_DIAS` (14), conservando
  siempre los 3 más recientes de cada base.
- **Ubicación**: `ETL_RESPALDOS_DIR` (por defecto `Documentos/respaldos_etl`, fuera del
  proyecto). Si esa carpeta se sincroniza con OneDrive, los respaldos quedan también
  fuera del equipo.

La capa Bronze no necesita este respaldo: es en sí misma la copia de los archivos de
origen (y desde ella se reconstruyen Silver y Gold: `python -m src.reprocesar`).

## 2. Lo que NO está en estos respaldos

Guárdelos en un gestor de contraseñas (son pocos y casi nunca cambian):

- `despliegue/airflow/.env`, sobre todo **`AIRFLOW_FERNET_KEY`**: sin ella no se pueden
  leer las Variables ni las Connections del respaldo de metadatos.
- **`ETL_SEUDONIMIZACION_SECRET`**: sin ella, los datos nuevos no coinciden con los
  seudónimos ya guardados.

## 3. Restaurar

Siempre desde `despliegue/airflow`, en WSL. Primero verifique la huella:

```bash
cd /mnt/c/Users/<usuario>/Documents/respaldos_etl
sha256sum -c warehouse__20261201T070000Z.sha256
```

### Warehouse (Silver y Gold)

```bash
cd /mnt/c/.../proyecto_python_data_engineering/despliegue/airflow
docker compose stop scheduler                      # que no corra ningún pipeline
docker compose exec -T warehouse psql -U warehouse_admin -d postgres \
    -c "DROP DATABASE hospital_dw WITH (FORCE)" -c "CREATE DATABASE hospital_dw"
docker compose exec -T warehouse pg_restore -U warehouse_admin -d hospital_dw --no-owner \
    < /mnt/c/Users/<usuario>/Documents/respaldos_etl/warehouse__20261201T070000Z.dump
docker compose start scheduler
```

Si `etl_service` debe seguir siendo dueño de los esquemas Gold, omita `--no-owner`.

### Base de Airflow

```bash
docker compose stop api-server scheduler dag-processor
docker compose exec -T postgres psql -U airflow -d postgres \
    -c "DROP DATABASE airflow WITH (FORCE)" -c "CREATE DATABASE airflow"
docker compose exec -T postgres pg_restore -U airflow -d airflow \
    < /mnt/c/Users/<usuario>/Documents/respaldos_etl/metadatos__20261201T070000Z.dump
docker compose up -d
```

## 4. Probar el DAG a mano

```bash
docker compose exec scheduler airflow dags unpause respaldo_bases_datos
docker compose exec scheduler airflow dags trigger respaldo_bases_datos
```
