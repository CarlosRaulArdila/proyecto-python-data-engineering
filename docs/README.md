# Documentación del proyecto

## Proyecto Python Data Engineering

Plantilla modular y reutilizable para construir pipelines de Ingeniería de Datos mediante Python, PostgreSQL, Docker y Apache Airflow.

## Índice

| Documento | Descripción |
|---|---|
| [Arquitectura](arquitectura.md) | Arquitectura general, componentes y flujo ETL |
| [Módulos](modulos.md) | Inventario de módulos Python |
| [Configuración](configuracion.md) | Configuración YAML, variables de entorno y conexiones |
| [Despliegue](despliegue.md) | Construcción de imagen Docker y despliegue con Airflow |
| [Operación](operacion.md) | Ejecución, supervisión, auditoría y mantenimiento |
| [Capa Bronze](capa_bronze.md) | Copia fiel de los archivos de origen en Parquet sobre S3 (SeaweedFS) |
| [Capa Gold](capa_gold.md) | Modelos dimensionales con dbt (`gold_hospital`, `gold_ventas`) |
| [Seudonimización](seudonimizacion.md) | Datos personales con HMAC (Ley 1581), clave y conversión de datos existentes |
| [Entrega continua](entrega_continua.md) | Publicación automática de la imagen en GHCR al crear un tag y uso desde Airflow |
| [Observabilidad](observabilidad.md) | Frescura de las fuentes, Gold al día y catálogo de datos navegable |
| [Fuentes de datos](fuentes.md) | CSV, Excel, Google Sheets y SharePoint: configuración y credenciales |
| [Respaldos](respaldos.md) | Respaldo diario verificado del warehouse y de Airflow, y cómo restaurar |
| [Nuevo pipeline](nuevo_pipeline.md) | Cómo crear un pipeline de otro dominio solo con configuración |
| [Cambios](../CHANGELOG.md) | Historial de versiones |

## Orden recomendado de lectura

1. Arquitectura.
2. Módulos.
3. Configuración.
4. Despliegue.
5. Operación.

## Tecnologías principales

- Python 3.12
- Pandas
- SQLAlchemy
- PostgreSQL 16
- Docker
- Apache Airflow 2.10.3
- Pytest

## Estado del proyecto

- **1.1.0 (Fase 1 - estabilización):** migraciones SQL versionadas, entorno
  `docker-compose` reproducible, orquestación sin subprocesos, detección de
  conflictos de clave, integración continua y pruebas contra PostgreSQL.
- **2.0.0 (Fase 2 - plantilla reutilizable):** esquema, reglas, clave de negocio
  y UPSERT declarados en `config.yaml`; ingesta incremental con linaje; un
  esquema de PostgreSQL por proyecto y un segundo pipeline de ejemplo (ventas)
  creado solo con configuración. Ver [Nuevo pipeline](nuevo_pipeline.md).
- **2.1.0 (Fase 3 - operación autónoma):** umbrales de calidad que detienen la carga,
  historial de rechazos en la base, alertas por correo y webhook, fábrica de DAG con
  horarios por pipeline, vistas de operación para BI y tablero HTML (`python -m src.tablero`).
- **3.0.0 (Fase 4 - escala):** arquitectura medallón completa: Bronze (copia fiel en
  Parquet sobre S3/SeaweedFS), Silver (PostgreSQL) y Gold (modelos dimensionales con dbt);
  seudonimización HMAC de datos personales (Ley 1581). Ver [Capa Bronze](capa_bronze.md),
  [Capa Gold](capa_gold.md) y [Seudonimización](seudonimizacion.md).
- **3.1.0 (Fase 5 - entrega continua):** la imagen se publica sola en GHCR al crear un
  tag y Airflow la descarga del registro; reproceso de Silver y Gold desde Bronze.
  Ver [Entrega continua](entrega_continua.md).
- **3.2.0 (Fase 6 - observabilidad):** alerta cuando una fuente deja de enviar datos,
  prueba de Gold al día con Silver y catálogo de datos navegable con linaje.
  Ver [Observabilidad](observabilidad.md).
- **3.3.0 (fuentes de datos):** además de CSV, fuentes en Excel, Google Sheets y
  SharePoint, con el mismo tratamiento de punta a punta. Ver [Fuentes de datos](fuentes.md).
- **4.2.0 (catálogos de valores):** una sola escritura por valor (p. ej. nombres de
  cirujanos), con aprendizaje de valores nuevos y revisión de posibles errores. Ver
  [Catálogos de valores](catalogos.md).
- **4.0.0 (plantilla neutra):** generador de pipelines (`python -m src.nuevo_pipeline crear
  <nombre>`), imagen `motor-etl`, plataforma Airflow 3.4 en el repositorio y respaldos
  automáticos verificados. Ver [Crear un pipeline nuevo](nuevo_pipeline.md),
  [Despliegue](despliegue.md) y [Respaldos](respaldos.md).

---

Documentación: versión 4.2.0
