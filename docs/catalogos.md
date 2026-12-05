# Catálogos de valores: una sola escritura por valor

Cuando un mismo valor se escribe de varias formas (mayúsculas, tildes, espacios,
guiones), un **catálogo** las unifica en su forma correcta antes de validar y cargar.
Ejemplo real: el nombre del cirujano en `pipelines/anestesia`.

```yaml
catalogos:
  cirujanos:
    aprender: true          # un valor nuevo se guarda como se escribió la PRIMERA vez
    primera_por: "fecha"    # "primera vez" = la fecha más antigua
    valores: ["María Jesús Puy", "Alex García-Faura", "Silvia Agramunt"]
    sinonimos:              # opcional: variantes que no son solo tildes/mayúsculas
      "Guilio Timillero": "Giulio Timillero"
  especialidades:
    aprender: false         # un valor desconocido no se aprende (una regla lo rechaza)
    valores: ["Repro", "Dental", "Oftalmo", "Andrología"]

esquema:
  columnas:
    - nombre: "cirujano"
      tipo: "texto"
      catalogo: "cirujanos"
```

## Cómo funciona

- Cada valor se compara por su **clave**: sin tildes, sin mayúsculas, sin signos y
  sin espacios repetidos. `MARIA JESUS PUY`, `maría jesús puy` y ` Maria  Jesus Puy`
  tienen la clave `maria jesus puy` y quedan como **María Jesús Puy**.
- Un valor que no está en la lista (p. ej. un cirujano nuevo) se **aprende** con la
  escritura de su primera aparición; las siguientes variantes se corrigen a esa forma.
- La corrección se aplica al lote **y a lo ya cargado** en Silver (y Gold lo recoge en
  la siguiente transformación): una corrección de hoy se aplica a todo el histórico,
  sin reprocesar las hojas.
- El catálogo vive en `<esquema>.etl_catalogo_valores` (etapa `normalizar_catalogos`,
  entre `limpiar` y `validar`).

## Revisar y corregir (sin publicar versiones)

Los errores de escritura que no son de tildes («Guilio» por «Giulio», «M. Benigna»,
solo el apellido) no se unen solos: se aprenden como un valor nuevo **con una
sugerencia**, para que alguien lo confirme.

```sql
-- Valores nuevos; los que se parecen a uno conocido aparecen primero
SELECT * FROM anestesia.vw_etl_catalogo_revision;

-- Confirmar la sugerencia (es la misma persona)
UPDATE anestesia.etl_catalogo_valores
   SET valor = sugerencia, origen = 'manual', fecha_actualizacion = now()
 WHERE catalogo = 'cirujanos' AND clave = 'guilio timillero';

-- O unir a mano una variante con su forma correcta
UPDATE anestesia.etl_catalogo_valores
   SET valor = 'Michaela Benigna', origen = 'manual', fecha_actualizacion = now()
 WHERE catalogo = 'cirujanos' AND clave = 'm benigna';

-- Si es una persona distinta: aceptar el valor tal como está
UPDATE anestesia.etl_catalogo_valores
   SET sugerencia = NULL, origen = 'manual', fecha_actualizacion = now()
 WHERE catalogo = 'cirujanos' AND clave = 'maria martinez';
```

En la siguiente ejecución (o al lanzar el DAG a mano) se corrigen todos los registros.
`origen = 'manual'` no lo cambia `config.yaml`.

Para corregir la escritura «oficial» de un nombre de la lista, edítela en
`config.yaml` (requiere publicar versión) o con un `UPDATE ... origen = 'manual'`.
