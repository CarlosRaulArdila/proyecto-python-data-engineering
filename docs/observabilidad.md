# Observabilidad y catálogo de datos

## 1. Qué cubre

| Pregunta | Respuesta |
|---|---|
| ¿Falló una ejecución? | Alertas de fallo (correo o webhook) y tablero (`python -m src.tablero`). |
| ¿Una fuente dejó de enviar datos? | **Frescura de las fuentes** (esta sección): alerta `ADVERTENCIA`. |
| ¿Gold quedó atrasado frente a Silver? | Prueba de dbt `assert_<dominio>_gold_al_dia_con_silver`. |
| ¿Qué significa cada tabla y columna? | **Catálogo de datos** navegable y comentarios en PostgreSQL. |

## 2. Frescura de las fuentes

El caso que las alertas de fallo no ven: un hospital deja de enviar su CSV (o envía
siempre el mismo). El pipeline termina `EXITOSO` sin datos nuevos y nadie se entera.

La etapa `evaluar_frescura` (última del pipeline) mide, por fuente, cuánto hace que
llegó un archivo con **contenido nuevo** (una huella SHA-256 que no se había visto)
y lo compara con un umbral:

```yaml
frescura:
  max_horas: 48            # por defecto para todas las fuentes
  accion: "advertir"       # advertir | fallar
  por_fuente:
    "Hospital 3": 168      # fuentes que envían con menos frecuencia
```

- `advertir`: la ejecución termina `EXITOSO` con la advertencia
  `Fuentes sin datos nuevos: Hospital 3: 72 h sin datos nuevos (máximo 48 h)`,
  que llega por los canales de alerta con estado `ADVERTENCIA`.
- `fallar`: la ejecución termina en fallo (la carga ya se hizo).
- Una fuente configurada que nunca envió datos también se reporta.

Consulta manual (código de salida 1 si alguna fuente está desactualizada):

```bash
python -m src.frescura
```

El tablero muestra la tabla **Frescura de las fuentes** en cada pipeline.

Elegir el umbral: un poco más que la frecuencia esperada de envío más un margen.
Fuentes diarias: 36–48 h. Semanales: 192 h.

## 3. Gold al día con Silver

Cada dominio tiene una prueba de dbt que falla si Silver tiene registros
actualizados después del último que llegó a los hechos de Gold
(`tests/assert_<dominio>_gold_al_dia_con_silver.sql`). Corre en cada `dbt build`;
si falla, la tarea `transformar_gold` falla y llega la alerta de Airflow.

## 4. Catálogo de datos

Después de cada `dbt build` exitoso, `python -m src.transformar` genera la
documentación de dbt en **un solo archivo HTML** autocontenido:

```
data/catalogo/hospital.html
data/catalogo/ventas.html
```

Se abre con doble clic, sin servidor. Muestra cada fuente, tabla y columna con su
descripción y tipo, las pruebas de datos y el **linaje** (grafo) desde Silver
hasta Gold. En Airflow se regenera en cada ejecución de `transformar_gold`.

- Carpeta configurable: `transformaciones.catalogo` (`false` lo desactiva).
- Si el catálogo falla, solo se avisa en el log: los datos ya quedaron construidos.
- Las descripciones también se guardan como **comentarios en PostgreSQL**
  (`persist_docs`), así que Power BI, DBeaver o cualquier cliente SQL las muestran.

Para documentar un modelo nuevo: agregue `description` al modelo y a cada columna
en su `_modelos.yml`. Las descripciones repetidas (claves, calendario) están en
`transformaciones/models/_documentacion.md` y se reutilizan con `{{ doc("...") }}`.
