# Entrega continua

## 1. Flujo

```
PR a main ──> CI (lint, pruebas, integración, build)
   │
merge ──> tag vX.Y.Z ──> Publicar imagen (.github/workflows/publicar.yml)
                           1. el tag coincide con la versión del código
                           2. lint y pruebas
                           3. build (con parches del SO del día) y push a
                              ghcr.io/<dueño>/hospital-etl:X.Y.Z y :X.Y
                              (con SBOM y procedencia)
                           4. la imagen publicada arranca el motor
                           5. escaneo de vulnerabilidades (informativo)
   │
Airflow ──> los DAG usan <ETL_IMAGEN_REPOSITORIO>:<VERSION_MOTOR>
            y Docker la descarga la primera vez que la necesita
```

No hay `docker build` manual: actualizar `dags/` (que trae la nueva `VERSION_MOTOR`)
basta para que la siguiente ejecución use la imagen publicada de esa versión.

## 2. Versionado

La versión vive en `config/config.yaml` (`proyecto.version`) y debe coincidir en
`dags/etl_fabrica_config.py` (`VERSION_MOTOR`), el `Dockerfile` (`ARG ETL_VERSION`),
`docker-compose.yml` y el `CHANGELOG.md`. `tests/test_version.py` lo verifica en
cada CI, y el workflow de publicación rechaza un tag que no coincida.

Las etiquetas publicadas son **inmutables** por convención: nunca se reescribe una
versión. Para corregir, se publica la siguiente (`X.Y.Z+1`).

## 3. Seguridad de la cadena de suministro

- Las acciones de GitHub se fijan por **SHA de commit**, no por etiqueta (las
  etiquetas se pueden mover; un ataque a trivy-action en 2026 lo hizo).
- La imagen no contiene secretos: `.dockerignore` excluye `.env`, `data/` y `logs/`.
- El workflow solo tiene permiso de escribir paquetes (`packages: write`) en el
  trabajo de publicación.
- SBOM y procedencia (`provenance: mode=max`) quedan adjuntos a la imagen en GHCR.
- Cada publicación aplica los parches de seguridad del sistema operativo del día
  (capa `ACTUALIZACION_SO` del Dockerfile, posterior a las dependencias de Python).
- Solo se publican etiquetas de versión (`X.Y.Z` y `X.Y`); no hay `latest`.

## 4. Configurar Airflow para usar el registro

Variable de Airflow:

```bash
docker compose exec scheduler airflow variables set ETL_IMAGEN_REPOSITORIO ghcr.io/<dueño>/hospital-etl
```

Sin esa Variable, los DAG usan la imagen local `hospital-etl:<versión>` (desarrollo).

**Paquete privado** (recomendado si el repositorio es privado): cree un token de
GitHub con solo `read:packages`, guárdelo como Connection de Airflow tipo Docker
y exponga su id al scheduler:

```bash
docker compose exec scheduler airflow connections add registro_ghcr \
    --conn-type docker --conn-host ghcr.io --conn-login <usuario> --conn-password <token>
# docker-compose.yaml de Airflow, entorno del scheduler:
#   ETL_REGISTRO_CONN_ID: registro_ghcr
```

**Paquete público**: no necesita credenciales.

## 5. Publicar una versión

1. PR con el cambio de versión en todos los archivos y la sección del CHANGELOG.
2. Merge a `main` y CI en verde.
3. `git switch main && git pull && git log --oneline -1` (debe ser el merge).
4. `git tag -a vX.Y.Z -m "..." && git push origin vX.Y.Z`.
5. Revisar el workflow **Publicar imagen** en la pestaña Actions.
