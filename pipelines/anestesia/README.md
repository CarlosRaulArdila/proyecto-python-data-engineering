# Pipeline: anestesia

Registro de procedimientos quirúrgicos con anestesia. Fuentes (Google Sheets, una
pestaña por año):

| Fuente (`origen`) | Libro | Pestaña |
|---|---|---|
| Datos 2026 · 2025 · 2024 · 2023 | DATOS | `Datos_2026`, `Datos_2025`, `2024`, `Datos_2023` |
| Marqués 2026 · 2025 | I. Marqués | `Copia de M_Datos_2026`, `M_Datos_2025` |

Generado con `python -m src.nuevo_pipeline crear anestesia`; no tiene código Python
propio: todo está en `config.yaml`.

| Elemento | Valor |
|---|---|
| Fuentes | 6 pestañas (`google_sheets`), cuenta de servicio de solo lectura |
| Silver | `anestesia.procedimientos` — un registro por `ID` + pestaña |
| Gold | `gold_anestesia` (hechos de procedimientos y `dim_fecha`) |
| Bronze | `s3://etl-bronze/anestesia` |
| DAG | `anestesia_etl_pipeline`: 6:00, 13:00 y 20:00 (Bogotá) |
| Frescura | avisa si `Datos 2026` o `Marqués 2026` pasan 72 h sin cambios; los años cerrados no se vigilan |

## Datos de salud (Ley 1581 de 2012: datos sensibles)

- **Nombre y teléfono del paciente no se descargan** (`excluir_columnas`): no llegan a
  disco, Bronze, logs ni base de datos.
- El **número de historia** se guarda **seudonimizado** (HMAC-SHA256) desde Bronze;
  permite contar pacientes y unir registros, pero no revela el número.
- Antecedentes, alergías y tratamiento (solo 2026) sí se cargan, como datos clínicos.

## Plantillas distintas por año

2026 usa otros encabezados («Clínica», «Fecha y Hora», «Fecha Control»...) y columnas
nuevas (peso, altura, antecedentes). Los `alias` del esquema los unifican con
2023–2025; las columnas que no existen en un año (`puede_faltar`) quedan vacías.
Si alguien cambia un encabezado en la hoja, la ejecución falla y avisa qué columna
falta (nunca carga datos mal ubicados).

## Seguimiento posterior a la cirugía

Las incidencias (pre, en clínica, en domicilio) y la técnica anestésica pueden estar
vacías: el registro de la cirugía se carga igual y, cuando se completa el seguimiento
en la hoja, la siguiente ejecución lo **actualiza** (UPSERT por `ID` + pestaña).

## Nombres de cirujanos (catálogo)

Cada cirujano queda con una sola escritura: la de la lista de `config.yaml`
(`catalogos.cirujanos`) o, si es nuevo, la de su primera aparición. Mayúsculas,
tildes y espacios se corrigen solos; los errores de escritura («Guilio», «M. Benigna»)
quedan para confirmar en `anestesia.vw_etl_catalogo_revision`. Ver docs/catalogos.md.

## Reglas de calidad

Edad 0–100, especialidad (Repro, Dental, Oftalmo, Andrología), peso 1–350 kg, altura
30–250 cm, ASA I–VI (con E opcional), horas y duración en formato 09:15, y fechas
`dd/mm/aaaa` («Fecha y Hora» de 2026: `24/11/2026 09:52`). Un registro que no cumple no se carga: queda en
`anestesia.etl_rechazos` con el motivo, para corregirlo en la hoja (en la siguiente
ejecución entra solo). Se avisa por correo si se rechaza más del 10 %.

| Para ver | Consulta |
|---|---|
| **Qué falta corregir** | `SELECT fuente, registro->>'registro_id' AS id, tipo, motivo FROM anestesia.vw_etl_rechazos_pendientes;` |
| Historial de rechazos (auditoría) | `SELECT * FROM anestesia.vw_etl_rechazos_resumen;` |

## Cambios en el contrato

Edite `config.yaml`. V005 (la tabla) ya está aplicada: una columna nueva va en una
migración nueva `migraciones/V007__agregar_<columna>.sql`.
