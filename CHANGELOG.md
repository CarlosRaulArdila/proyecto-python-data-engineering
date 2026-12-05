# Historial de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y versionado semántico.

## [Sin publicar]

## [4.2.0] - 2026-12-05 - Catálogos de valores y reglas de anestesia

### Añadido
- **Catálogos de valores** (`catalogos` en config.yaml, columna `catalogo`): unifican
  las escrituras de un mismo valor (mayúsculas, tildes, espacios, guiones). Un valor
  nuevo se aprende con su primera escritura; las variantes con errores de escritura
  quedan con una sugerencia para revisar (`vw_etl_catalogo_revision`). Las
  correcciones se aplican también a lo ya cargado. Tabla `etl_catalogo_valores`,
  etapa `normalizar_catalogos`. Ver docs/catalogos.md.
- anestesia: catálogo de 83 cirujanos y de especialidades; reglas de especialidad
  permitida, edad 0–100 y horas/duración con formato 09:15 (migración V008).
- Vista `vw_etl_rechazos_pendientes`: solo los rechazos de la última vez que se procesó
  cada fuente (lo que falta corregir); al corregir y reprocesar desaparecen. El
  historial sigue en `etl_rechazos` / `vw_etl_rechazos_resumen`. Incluida en la
  plantilla de pipelines nuevos y en `anestesia` (migración V007).

### Corregido
- Airflow: margen de 60 s en la validación de los tokens de las tareas
  (`AIRFLOW__API_AUTH__JWT_LEEWAY`). Un salto del reloj de WSL hizo que el api-server
  rechazara una tarea ("The token is not yet valid (iat)") y su alerta por correo.

## [4.1.1] - 2026-12-05 - Fechas mal digitadas y arranque con WSL

### Corregido
- Una fecha con el año mal digitado (p. ej. `11/03/0204`) detenía todo el pipeline;
  ahora ese registro se rechaza como «Fecha inválida» (años admitidos: 1900–2100).
- Airflow (`despliegue/airflow`): si los contenedores arrancan antes de que Windows
  monte `C:` en WSL, las carpetas del proyecto quedaban vacías y los DAG desaparecían
  sin aviso. api-server, scheduler y dag-processor ahora verifican sus montajes al
  arrancar y, si están vacíos, terminan con error para que Docker los reinicie.

## [4.1.0] - 2026-12-05 - Fuentes reales: plantillas distintas y datos de salud

### Añadido
- **Pipeline `anestesia`**: registro quirúrgico desde Google Sheets (libros DATOS
  2023–2026 e I. Marqués 2025–2026, 6 pestañas), con datos de salud protegidos.
- Esquema: `alias` (encabezados alternativos en el origen, sin importar tildes,
  mayúsculas ni espacios; `*` admite el resto del texto), `puede_faltar` (una fuente
  puede no traer la columna) y `formato` en fechas (p. ej. `%d/%m/%Y`, varios en orden).
- Fuentes `google_sheets`: `excluir_columnas` descarta datos personales al descargar,
  antes de escribir nada en disco.
- Frescura: `por_fuente: {"Fuente histórica": false}` deja de vigilar una fuente cerrada.
- Validación de columnas `booleano` (sí/no): un valor no reconocido rechaza el registro
  en lugar de detener el pipeline.

### Corregido
- Columnas opcionales vacías: un entero vacío detenía la carga y un texto vacío se
  guardaba como "nan"; ahora se guardan como NULL.
- Bronze seudonimiza también cuando el encabezado del origen es un alias.
- Fechas día/mes: con `formato` ya no se interpretan como mes/día.
- Respaldos: si no está instalado `pg_dump`/`pg_restore` de la misma versión mayor que el
  servidor, el respaldo falla con un mensaje claro en lugar de usar otra versión del PATH
  (un cliente más nuevo genera respaldos que PostgreSQL 16 no puede restaurar).
- CI: la integración instala `postgresql-client-16` y anota en el resumen las pruebas
  que fallen.

## [4.0.0] - 2026-11-30 - Plantilla neutra: generador de pipelines, Airflow 3 y respaldos

### Añadido
- **Generador de pipelines** (`python -m src.nuevo_pipeline crear <nombre>`): crea
  `pipelines/<nombre>/` con `config.yaml` comentado, migraciones (tablas de control,
  rechazos, vistas, **tabla Silver generada desde el esquema** y permisos mínimos del
  usuario de servicio con su esquema `gold_<nombre>`), datos de ejemplo, README de pasos
  y modelos dbt (fuente, staging, hechos incrementales y `dim_fecha`), y registra el
  dominio en `dbt_project.yml`. `generar <nombre>` regenera tabla, permisos y modelos
  faltantes tras editar el esquema. Plantillas en `plantillas/pipeline/`.
- **Plataforma en el repositorio** (`despliegue/airflow/`): Airflow 3.4.0 (api-server,
  scheduler y dag-processor), warehouse PostgreSQL 16 y SeaweedFS 4.53 en un solo
  `docker-compose.yaml`, con la imagen de Airflow (`Dockerfile`) y `.env.example`.
  Usuarios con el gestor FAB; Execution API firmada con JWT.
- `migrar_desde_airflow2.sh`: migración guiada desde `~/airflow-docker` (Airflow 2.10)
  con respaldo previo de la base de metadatos y plan de vuelta atrás.
- `.gitattributes`: los scripts `.sh` siempre con saltos de línea LF.

- **Respaldos automáticos** (DAG `respaldo_bases_datos`, diario a las 02:00): `pg_dump -Fc`
  del warehouse y de la base de Airflow con huella SHA-256, **restauración de prueba**
  del warehouse en una base temporal con comparación de filas por tabla, y retención
  (14 días, mínimo 3 por base). Destino `ETL_RESPALDOS_DIR` (fuera del proyecto).
  Guía de restauración en `docs/respaldos.md`.
  Usa `pg_dump`/`pg_restore` de la misma versión mayor que el servidor (la imagen de
  Airflow trae clientes 16, 18 y 19; uno más nuevo genera respaldos que PostgreSQL 16
  no puede restaurar).
- `dags/.airflowignore`: Airflow no analiza los módulos auxiliares (`etl_*.py`).

### Cambiado
- **BREAKING: la imagen se llama `motor-etl`** (antes `hospital-etl`), porque el motor
  no es específico de un sector: `ghcr.io/<dueño>/motor-etl:X.Y.Z`. Actualice la Variable
  de Airflow `ETL_IMAGEN_REPOSITORIO`. Las imágenes `hospital-etl` publicadas siguen
  disponibles. `hospital` y `ventas` quedan como pipelines de ejemplo.
- La alerta de fallo de Airflow pasa a `dags/etl_alertas_airflow.py`, compartida por
  todos los DAG.
- La fábrica de DAG usa el Task SDK de Airflow 3 (`airflow.sdk`), con compatibilidad
  con Airflow 2 durante la migración.

### Seguridad
- Airflow 2 llegó al fin de su soporte el 22 de abril de 2026; la plataforma pasa a
  Airflow 3.4.0, con soporte vigente.

## [3.3.0] - 2026-11-29 - Fuentes de datos: Excel, Google Sheets y SharePoint

### Añadido
- **Tipos de fuente** (`tipo` en cada fuente de `config.yaml`): `csv` (por defecto),
  `excel` (con `hoja`), `google_sheets` y `sharepoint`. Ver `docs/fuentes.md`.
- **Etapa `extraer`** (`src/extraccion.py`, primera del pipeline): descarga Google Sheets
  (API de Sheets, cuenta de servicio de solo lectura) y SharePoint u OneDrive (Microsoft
  Graph, permiso `Sites.Selected`) a `data/aterrizaje/<pipeline_id>/`. Desde ahí siguen el
  mismo camino que un archivo local (huella, incremental, Bronze, linaje, frescura).
  Reintentos ante HTTP 429 y 5xx; si una descarga falla, el pipeline falla.
- Lectura de Excel (`.xlsx`, `.xlsm`) en la consolidación y en Bronze, conservando ceros
  iniciales. Los Excel sueltos en `raw/` también se avisan como no configurados.
- Credenciales nuevas, solo en el entorno: `ETL_GOOGLE_SECRET_JSON` o
  `GOOGLE_APPLICATION_CREDENTIALS`, y `ETL_SHAREPOINT_TENANT_ID`, `_CLIENT_ID`,
  `_CLIENT_SECRET` (Variables de Airflow en la fábrica de DAG).
- Dependencia: `google-auth` 2.63.1.

### Cambiado
- El reproceso desde Bronze restaura todas las fuentes como CSV (`<fuente>__<archivo>.csv`),
  vengan de CSV, Excel, Google Sheets o SharePoint, y omite la etapa `extraer`.

### Corregido
- La tarea `transformar_gold` de Airflow no montaba `data/` ni `logs/`: el catálogo
  (`data/catalogo/`) y el log de dbt quedaban dentro del contenedor y se perdían.
  Solo cambia `dags/`; no requiere una imagen nueva.

## [3.2.0] - 2026-11-29 - Fase 6: observabilidad y catálogo

### Añadido
- **Frescura de las fuentes** (`src/frescura.py`): nueva etapa final `evaluar_frescura`
  que avisa (alerta `ADVERTENCIA`) o falla cuando una fuente pasa más de
  `frescura.max_horas` sin enviar datos nuevos (huellas SHA-256 no vistas). Umbrales por
  fuente con `por_fuente`. Consulta manual: `python -m src.frescura`. Sin permisos nuevos.
- Tabla **Frescura de las fuentes** en el tablero de operación.
- **Catálogo de datos**: cada `dbt build` exitoso genera `data/catalogo/<dominio>.html`
  (documentación de dbt autocontenida, con linaje) y guarda las descripciones como
  comentarios en PostgreSQL (`persist_docs`).
- Descripción de todas las tablas y columnas de Silver y Gold.
- Pruebas `assert_<dominio>_gold_al_dia_con_silver`: fallan si Gold se atrasa frente a Silver.
- Documentación: `docs/observabilidad.md`.

### Cambiado
- `registrar_ingesta` deja de ser la última etapa: la sigue `evaluar_frescura`.
- El reproceso desde Bronze omite la etapa de frescura.

## [3.1.1] - 2026-11-29

### Seguridad
- La imagen aplica los parches de seguridad de Debian (`apt-get upgrade`) en una capa
  posterior a las dependencias de Python. El workflow de publicación la reconstruye en
  cada ejecución (`ACTUALIZACION_SO`), así que cada versión publicada trae los parches del
  día. Corrige CVE-2026-124851 (`libzstd1`, HIGH) detectada por el escaneo de la v3.1.0.

### Cambiado
- La publicación ya no crea la etiqueta `latest` (no es reproducible); solo `X.Y.Z` y `X.Y`.

## [3.1.0] - 2026-11-29 - Fase 5: entrega continua

### Añadido
- **Publicación automática de la imagen** (`.github/workflows/publicar.yml`): al subir un
  tag `vX.Y.Z`, verifica que coincida con la versión del código, corre lint y pruebas,
  publica `ghcr.io/<dueño>/hospital-etl:X.Y.Z` y `:X.Y` con SBOM y procedencia, comprueba
  que la imagen arranca y escanea vulnerabilidades (informativo).
- **Airflow toma la imagen del registro:** Variable `ETL_IMAGEN_REPOSITORIO`; la etiqueta es
  siempre `VERSION_MOTOR`. Registro privado con `ETL_REGISTRO_CONN_ID` (Connection Docker).
- **Reproceso desde Bronze** (`python -m src.reprocesar`): reconstruye Silver y Gold desde
  los Parquet, por fuente y rango de fechas, con vista previa y auditoría `reproceso`.
- `tests/test_version.py`: la versión debe coincidir en config, DAG, Dockerfile, compose
  y CHANGELOG.
- Documentación: `docs/entrega_continua.md`.

### Cambiado
- La seudonimización es idempotente: un valor que ya es seudónimo no se vuelve a aplicar.
- Las acciones de GitHub del CI se fijan por SHA de commit.

## [3.0.0] - 2026-11-29 - Fase 4: escala

### Cambios incompatibles
- `numero_historia` se guarda como seudónimo HMAC-SHA256 en Silver, rechazos, Bronze y Gold.
  Cualquier consumidor del número en claro debe usar el seudónimo.
- Los pipelines con columnas `seudonimizar: true` exigen `ETL_SEUDONIMIZACION_SECRET`, y los
  que tienen `bronze.ruta` en S3 exigen `ETL_S3_*`: sin ellos, el pipeline falla.
- Imagen `hospital-etl:3.0.0` (incluye dbt y pyarrow).

### Actualizar desde 2.1.0
1. Respaldo de la base (`pg_dump`).
2. Generar `ETL_SEUDONIMIZACION_SECRET` (`.env` y Variable de Airflow) y guardarla en un
   gestor de secretos.
3. Como administrador: `python -m src.migrar` (V008) y `python -m src.seudonimizacion --convertir`.
4. Crear los esquemas `gold_<dominio>` con `etl_service` como dueño y ejecutar
   `python -m src.transformar --full-refresh`.
5. Levantar SeaweedFS, crear el bucket `etl-bronze`, configurar `ETL_S3_*` y ejecutar
   `python -m src.bronze --todos` en los pipelines incrementales.
6. Construir `hospital-etl:3.0.0` y actualizar `dags/`.

### Añadido
- **Capa Gold con dbt** (`transformaciones/`, dbt-core 1.12.7 y dbt-postgres 1.11.0):
  modelos en estrella por dominio, en los esquemas `gold_hospital` y `gold_ventas`.
  - Hechos incrementales (`delete+insert` por `fecha_actualizacion`) y dimensiones con
    claves sustitutas `md5`; `dim_fecha` generada a partir de los datos.
  - Pruebas de datos: `unique`, `not_null`, `relationships`, `accepted_values` y pruebas
    de negocio en SQL. `dbt build` falla si alguna no se cumple.
  - `src/transformar.py` (`python -m src.transformar`) y sección `transformaciones` en
    `config.yaml`.
  - La fábrica de DAG agrega la tarea `transformar_gold` después de `ejecutar_pipeline_etl`
    cuando el config tiene `transformaciones`.
  - Documentación: `docs/capa_gold.md`.
  - `python -m src.transformar --full-refresh` reconstruye también los hechos.
- **Seudonimización de datos personales** (Ley 1581): `src/seudonimizacion.py`.
  - Propiedad `seudonimizar: true` en el esquema; `numero_historia` se guarda como
    HMAC-SHA256 (64 caracteres hex), aplicado en la consolidación: ningún archivo
    intermedio, rechazo, tabla ni modelo Gold guarda el valor en claro.
  - Clave en `ETL_SEUDONIMIZACION_SECRET` (`.env` y Variable de Airflow). Sin clave,
    el pipeline falla antes de leer datos.
  - Migración `V008`: `numero_historia` pasa a `VARCHAR(64)`.
  - Conversión única de datos existentes, idempotente y en una transacción:
    `python -m src.seudonimizacion --convertir`.
  - Documentación: `docs/seudonimizacion.md`.
- **Capa Bronze** (`src/bronze.py`, pyarrow 26.0.1): copia fiel de cada archivo de origen
  en Parquet (`zstd`), particionada por `fuente` y `fecha_ingesta`, con columnas de linaje.
  - Destino S3 compatible (SeaweedFS 4.53 en local; AWS S3 o Ceph solo con configuración)
    o carpeta local. Credenciales en `ETL_S3_*`, nunca en el YAML.
  - Idempotente por huella SHA-256: cada archivo se guarda una sola vez.
  - Las columnas seudonimizadas también se seudonimizan en Bronze.
  - Nueva tarea `bronze` después de `consolidar` en los dos pipelines.
  - Carga inicial de los archivos actuales: `python -m src.bronze --todos`.
  - Plantilla de identidades S3 de mínimo privilegio: `infraestructura/seaweedfs/`.
  - Documentación: `docs/capa_bronze.md`.

## [2.1.0] - 2026-11-26 - Fase 3: operación autónoma

### Eliminado
- `dags/hospital_etl_dag.py`: reemplazado por la fábrica (mismo `dag_id`, conserva el historial).

### Añadido
- **Umbrales de calidad** (sección `calidad` y módulo `src/calidad.py`):
  `max_porcentaje_rechazo`, `min_registros_extraidos` y `accion` (`fallar` o `advertir`).
  - Nueva etapa `evaluar_calidad` entre la validación y la carga: con `fallar`, la
    ejecución se detiene **antes de escribir en la base** y los archivos se reintentan.
  - Con `advertir`, se carga y el incumplimiento queda en la nueva columna
    `etl_auditoria.advertencias` (migraciones `V005` y `ventas/V003`).
  - Si no hubo archivos nuevos (ingesta incremental) no se evalúan los umbrales.
- **Historial de rechazos en la base** (`src/rechazos.py`, migraciones `V006` y `ventas/V004`):
  tabla `etl_rechazos` con `run_id`, `tipo` (`incompleto`, `duplicado`, `conflicto_clave`,
  `regla_negocio`), `motivo`, `fuente` y el registro original en JSONB. Ya no se pierde el
  historial al sobrescribir los CSV.
  - Nueva etapa `registrar_rechazos`, después de validar y antes de los umbrales: los rechazos
    quedan guardados aunque un umbral detenga la carga.
  - Los CSV de incompletos y duplicados incluyen `motivo_rechazo`
    (por ejemplo, `Campos obligatorios vacíos: edad`).
- **Alertas** (`src/alertas.py`, sección `alertas`): por correo (SMTP con STARTTLS o SSL)
  y por webhook (formatos `slack`, `teams` y `generico`), solo con la librería estándar.
  - `notificar_en`: `FALLIDO`, `PARCIAL`, `ADVERTENCIA` (EXITOSO con advertencias), `EXITOSO`.
  - Secretos solo en variables de entorno o `.env` (`ETL_SMTP_*`, `ETL_ALERTA_DESTINATARIOS`,
    la URL del webhook); nunca en el YAML.
  - Una alerta que no se puede enviar nunca hace fallar el pipeline.
  - `python -m src.alertas --prueba` envía una alerta de ejemplo.
- **Fábrica de DAG** (`dags/fabrica_pipelines_etl.py` y `dags/etl_fabrica_config.py`):
  un DAG por cada `config/config.yaml` y `pipelines/*/config.yaml`, sin escribir código.
  - Sección `orquestacion` por pipeline: `horario` (cron o null), `zona_horaria`,
    `reintentos_migraciones`, `tiempo_maximo_minutos`, `conexion_airflow`, `etiquetas`, `activo`.
  - Hospital programado a las 6:00 y ventas a las 6:30 (America/Bogota).
  - Las variables de correo llegan al contenedor desde Variables de Airflow
    (`ETL_SMTP_*`, `ETL_ALERTA_DESTINATARIOS`); si no existen, no se envía correo.
  - Alerta de Airflow cuando una tarea falla por algo que el pipeline no pudo reportar
    (imagen inexistente, contenedor que no arranca, tiempo agotado, migraciones). Los
    FALLIDO del pipeline no se duplican: ya los avisa el propio pipeline.
  - La tarea del pipeline no se reintenta automáticamente (las migraciones, sí).
  - Validado contra Airflow 2.10.3 y apache-airflow-providers-docker 3.14.0.
- **Tablero de operación**:
  - Vistas SQL en cada esquema (migraciones `V007` y `ventas/V005`, idénticas): `vw_etl_salud`
    (OK, ADVERTENCIA, FALLANDO, o ATRASADO tras más de 26 h sin éxito), `vw_etl_ejecuciones`,
    `vw_etl_calidad_diaria`, `vw_etl_rechazos_resumen` y `vw_etl_linaje`. Son la capa estable
    para Power BI u otras herramientas.
  - `python -m src.tablero`: página HTML autocontenida (sin recursos externos) con la salud,
    los indicadores, las tendencias, las últimas ejecuciones, los motivos de rechazo y el
    linaje de todos los pipelines. Modo claro y oscuro, tooltip por barra, estados con
    ícono y texto.
- Marcador `{{zona_horaria}}` en las migraciones (`orquestacion.zona_horaria`, por defecto UTC).
- Dockerfile: la versión se declara después de instalar las dependencias (cambiarla ya no
  vuelve a descargar nada), caché de descargas de pip con BuildKit y tolerancia a redes
  lentas (`PIP_DEFAULT_TIMEOUT=120`, `PIP_RETRIES=10`).
- Prueba que importa cada módulo de `src/` en un proceso limpio (detecta importaciones
  circulares).
- Las etapas reciben en el contexto las métricas acumuladas (`metricas`), el detalle
  de todo lo que devolvieron (`detalle`) y la lista de `advertencias`.
- La consolidación informa `archivos_procesados`.

### Notas de actualización desde 2.0.0
Versión menor: las secciones nuevas de `config.yaml` son opcionales.
1. Agregar a `pipeline.tareas`, después de `validar`, las etapas `registrar_rechazos`
   y `evaluar_calidad` (en ese orden), y opcionalmente las secciones `calidad`,
   `alertas` y `orquestacion`.
2. Aplicar las migraciones con un usuario con permisos de DDL (hospital: `V005` a `V007`;
   ventas: `V003` a `V005`) y otorgar al usuario de servicio `SELECT, INSERT` sobre
   `etl_rechazos` y `SELECT` sobre las vistas `vw_etl_*`.
3. Retirar `dags/hospital_etl_dag.py` y montar `config/` y `pipelines/` en el scheduler
   (ver `docs/despliegue.md`). Opcional: Variables de Airflow `ETL_SMTP_*` y
   `ETL_ALERTA_DESTINATARIOS` para las alertas.
4. Reconstruir la imagen: `docker build --build-arg ETL_VERSION=2.1.0 -t hospital-etl:2.1.0 .`

## [2.0.0] - 2026-11-25 - Fase 2: plantilla reutilizable

### Añadido
- **Esquema (contrato de datos) en `config.yaml`**: columnas, tipo (`texto`, `entero`,
  `decimal`, `fecha`, `booleano`), obligatoriedad, longitud máxima y columnas derivadas.
  Módulo `src/esquema.py`.
  - Cada fuente debe tener las columnas del esquema; si falta alguna, el pipeline falla
    indicando el archivo y la columna.
  - Las columnas de la fuente que no están en el esquema se descartan con un aviso.
  - Solo las columnas obligatorias determinan si un registro está incompleto.
  - La conversión de tipos antes de la carga se hace según el esquema.
- **Reglas de negocio en `config.yaml`** (sección `reglas`) con el motor `src/reglas.py`:
  - Tipos: `rango` (con límites inclusivos o exclusivos), `valores_permitidos` y `patron`.
  - Reglas automáticas desde el esquema: obligatoria, tipo (fecha, entero, decimal)
    y `longitud_max`.
  - La configuración se valida al iniciar (columna inexistente, tipo desconocido,
    parámetros faltantes, regex inválida, rango sobre columna no numérica).
  - Propiedad `etiqueta` en el esquema para los mensajes de rechazo.
- **UPSERT generado desde la configuración** (`cargar_incremental.py`):
  columnas del esquema, `ON CONFLICT` sobre `pipeline.clave_negocio`, actualización
  de las demás columnas solo si cambian (o de `base_datos.columnas_actualizables`)
  y `base_datos.columna_actualizacion` opcional. Sin columnas actualizables usa `DO NOTHING`.
- Verificación previa de la tabla destino: si no existe o le faltan columnas del
  esquema, el pipeline falla con un mensaje que indica cuáles.
- **Ingesta incremental y linaje** (`src/ingesta.py`, migración `V004`):
  - Las fuentes admiten `patron` (comodines, para lotes) además de `archivo`.
  - `ingesta.modo`: `completa` (todos los archivos) o `incremental` (solo los no
    cargados antes, identificados por hash SHA-256 aunque cambien de nombre).
  - Tabla `etl_archivos_procesados`: archivo, fuente, hash, tamaño, registros y
    `run_id` de cada ejecución exitosa.
  - Nueva etapa final `registrar_ingesta`: registra los archivos solo si todas las
    etapas anteriores terminaron bien; si la carga falla se reintentan.
  - Las etapas pueden recibir el contexto de la ejecución (`run_id`, `pipeline_id`,
    errores previos) declarando un parámetro.
- **Multi-proyecto: pipeline de ejemplo de ventas** (`pipelines/ventas/`), creado solo con
  configuración, migraciones y datos, sin código Python nuevo. Guía en `docs/nuevo_pipeline.md`.
  - `pipeline.columna_fuente`: nombre de la columna derivada con la fuente (antes
    `hospital_origen` fijo en el código).
  - `migraciones.directorio`: cada proyecto tiene sus migraciones, y su historial en
    `<base_datos.esquema>.etl_migraciones`. `src.migrar` crea el esquema si no existe.
  - Marcador `{{esquema}}` en los archivos SQL de migración.
  - La imagen Docker incluye `pipelines/`; se elige el pipeline con `ETL_CONFIG_PATH`.
- `src/sql_utils.py`: validación estricta de nombres de tablas y columnas antes de
  usarlos en SQL (los nombres del esquema deben ser identificadores en minúsculas).

### Cambiado
- Los textos compuestos solo por espacios cuentan como vacíos en la limpieza.
- Ya no hay nombres ni tipos de columnas escritos en el código del motor
  (`dtype={"numero_historia": str}`, `COLUMNAS_ENTERAS`).
- La validación es vectorizada: 200 000 registros en ~0,4 s (antes ~47 s con `iterrows`).
- Las listas de especialidades y técnicas anestésicas pasan de `validar_reglas.py` a `config.yaml`.
- La auditoría usa `base_datos.tabla_auditoria` en lugar de `public.etl_auditoria` fijo.
- `pipeline.clave_negocio` es obligatoria y se valida al cargar la configuración.
- Sin esquema, la lectura de CSV trata todo como texto (antes solo `numero_historia`).

### Notas de actualización desde 1.1.0
Versión mayor: el formato de `config.yaml` cambia.
1. Secciones nuevas obligatorias: `esquema` y `pipeline.columna_fuente`
   (`pipeline.clave_negocio` pasa a ser obligatoria). Opcionales: `reglas`,
   `ingesta`, `migraciones`, `base_datos.tabla_archivos`, `base_datos.columna_actualizacion`.
2. Agregar la etapa `registrar_ingesta` al final de `pipeline.tareas`.
3. Aplicar la migración `V004` con un usuario con permisos de DDL y otorgar
   `SELECT, INSERT` sobre `etl_archivos_procesados` al usuario de servicio.
4. Reconstruir la imagen: `docker build --build-arg ETL_VERSION=2.0.0 -t hospital-etl:2.0.0 .`

## [1.1.0] - 2026-11-25 - Fase 1: estabilización

### Añadido
- Migraciones SQL versionadas en `sql/migraciones/` y aplicador `python -m src.migrar`
  (idempotente, con bloqueo consultivo y verificación de checksum en `public.etl_migraciones`).
  - `V001`: tabla `hospital_registros` e **índice único de la clave de negocio**
    que exige el `ON CONFLICT` de la carga incremental (solo se crea si no existe uno equivalente).
  - `V002`: tabla `etl_auditoria` con índices (antes no estaba en el repositorio).
  - `V003`: columnas `fecha_creacion` y `fecha_actualizacion` en la tabla destino.
- `docker-compose.yml` con warehouse PostgreSQL, migraciones y motor ETL.
- `.env.example` con todas las variables documentadas.
- `src/registro_logs.py`: logs a consola y archivo con el `run_id` en cada línea.
- Detección de **conflictos de clave de negocio** (`registros_conflicto_clave.csv`).
- Aviso de CSV presentes en `data/raw` que no están declarados en `config.yaml`.
- Validaciones: edad y duración deben ser números enteros.
- Estado de auditoría `PARCIAL` cuando `detener_si_falla: false`.
- DAG: tarea `aplicar_migraciones` antes del pipeline y 2 reintentos por tarea.
- CI en GitHub Actions: Ruff, pruebas unitarias con cobertura, pruebas de integración
  contra PostgreSQL 16 y construcción de la imagen Docker.
- `requirements-dev.txt`, `ruff.toml`, `CHANGELOG.md`.
- 35 pruebas nuevas (54 unitarias y 3 de integración en total).
- Checksum de migraciones independiente de los finales de línea (CRLF/LF).

### Cambiado
- `ejecutar_pipeline.py` ejecuta las etapas **en el mismo proceso** y cada etapa
  **devuelve sus métricas**; se eliminaron los subprocesos, la lectura de la salida
  con expresiones regulares y las comparaciones con nombres de archivo.
- `pipeline.tareas` en `config.yaml` declara `nombre`, `modulo` y `funcion`.
- La auditoría de inicio está dentro del manejo de errores: si no puede registrarse,
  el pipeline no se ejecuta y termina con código 1.
- `conexion_db.py` crea el engine de forma perezosa (`obtener_engine`): importar
  el código ya no exige credenciales y los tests unitarios funcionan sin `.env`.
- La carga incremental normaliza los enteros (`33.0` → `33`), acepta un DataFrame
  vacío y valida el nombre de la tabla contra una lista blanca y un patrón.
- `configuracion.py` valida las secciones obligatorias y admite `ETL_CONFIG_PATH`
  y rutas absolutas.
- Sin rutas absolutas en `generar_datos.py`, `ejecutar_pipeline.bat` y el DAG
  (este último usa variables de entorno con los valores actuales por defecto).
- Versión única 1.1.0 en `config.yaml`, imagen Docker (`ETL_VERSION`) y DAG.
- La imagen Docker incluye `sql/` y excluye tests, docs y DAGs.

### Eliminado
- `src/cargar_postgresql.py` (carga completa con `TRUNCATE`, sustituida por la carga incremental).

### Obsoleto
- `src/crear_tabla.py`: delega en `python -m src.migrar`.

### Notas de actualización desde 1.0.0
1. Ejecutar `python -m src.migrar` sobre la base existente (no borra datos).
2. Reconstruir la imagen: `docker build --build-arg ETL_VERSION=1.1.0 -t hospital-etl:1.1.0 .`
3. Ejecutar los módulos con `python -m src.<modulo>` desde la raíz del proyecto.

## [1.0.0]
- Pipeline ETL modular, carga incremental, Docker, Airflow, auditoría y 22 pruebas.
