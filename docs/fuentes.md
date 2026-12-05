# Fuentes de datos

Cada fuente de `config.yaml` declara su `tipo`. Todas siguen después el mismo camino:
huella SHA-256, ingesta incremental, Bronze, seudonimización, validación, Silver,
linaje, frescura y Gold.

| Tipo | De dónde | Credencial |
|---|---|---|
| `csv` (por defecto) | `raw/` (`archivo` o `patron`) | — |
| `excel` | `raw/` (`archivo` o `patron`), hoja con `hoja` | — |
| `google_sheets` | Se descarga con la API de Google Sheets | Cuenta de servicio de Google |
| `sharepoint` | Se descarga con Microsoft Graph (SharePoint u OneDrive) | Registro de aplicación de Microsoft Entra |

## 1. CSV y Excel

```yaml
fuentes:
  - nombre: "Hospital 4"
    tipo: excel
    archivo: "hospital_4.xlsx"     # o patron: "hospital_4_*.xlsx"
    hoja: "Cirugias"               # opcional: por defecto, la primera hoja
```

- Formatos: `.csv`, `.xlsx` y `.xlsm`. Los `.xls` (Excel 97-2003) se deben guardar como `.xlsx`.
- La primera fila de la hoja son los encabezados (los nombres de columna del esquema).
- Las columnas de texto conservan los ceros iniciales (`004001`).

## 2. Google Sheets

```yaml
  - nombre: "Hospital 5"
    tipo: google_sheets
    hoja_id: "1AbCdEf..."          # de la URL: docs.google.com/spreadsheets/d/<hoja_id>/edit
    pestana: "Datos"               # opcional: por defecto, la primera pestaña
```

Configuración (una vez):

1. En Google Cloud, en el proyecto de la cuenta de servicio, habilite **Google Sheets API**.
2. Comparta cada hoja con el correo de la cuenta de servicio
   (`...@....iam.gserviceaccount.com`) como **Lector**.
3. Credencial:
   - Local: `GOOGLE_APPLICATION_CREDENTIALS=C:/ruta/cuenta_servicio.json` en `.env`.
   - Airflow: Variable `ETL_GOOGLE_SECRET_JSON` con el **contenido** del JSON
     (Airflow la oculta porque el nombre contiene `SECRET`).

Se usa el permiso `spreadsheets.readonly`: la cuenta de servicio no puede modificar hojas.

**Datos personales que el pipeline no necesita** (nombres, teléfonos): declárelos en
`excluir_columnas` y se descartan al descargar, antes de escribir nada en disco; no
llegan a Bronze, logs ni base de datos. Admite `*` y no distingue tildes ni mayúsculas.

```yaml
    excluir_columnas: ["Nombre del Paciente", "Teléfono"]
```

## 3. SharePoint (y OneDrive empresarial)

```yaml
  - nombre: "Hospital 6"
    tipo: sharepoint
    sitio: "empresa.sharepoint.com/sites/clinica"
    ruta: "Reportes/2026/cirugias.xlsx"   # dentro de la biblioteca de documentos
    biblioteca: "Documentos"              # opcional: por defecto, la principal
    hoja: "Cirugias"                      # opcional, si es Excel
```

Configuración (una vez, requiere un administrador de Microsoft 365):

1. **Microsoft Entra → Registros de aplicaciones → Nuevo registro** (por ejemplo, `etl-sharepoint-lectura`).
2. **Permisos de API → Microsoft Graph → Permisos de aplicación → `Sites.Selected`**
   y **Conceder consentimiento de administrador**. Con este permiso la aplicación no
   ve ningún sitio hasta que se le autorice uno.
3. Autorizar **solo lectura** en cada sitio (un administrador, por ejemplo desde
   Graph Explorer, con `Sites.FullControl.All`):
   ```http
   POST https://graph.microsoft.com/v1.0/sites/empresa.sharepoint.com:/sites/clinica:/permissions
   { "roles": ["read"],
     "grantedToIdentities": [{ "application": { "id": "<client-id>", "displayName": "etl-sharepoint-lectura" } }] }
   ```
4. **Certificados y secretos → Nuevo secreto de cliente** (anote su vencimiento).
5. Credenciales (`.env` local y Variables de Airflow):
   `ETL_SHAREPOINT_TENANT_ID`, `ETL_SHAREPOINT_CLIENT_ID`, `ETL_SHAREPOINT_CLIENT_SECRET`.

## 4. Cómo funciona la descarga

La etapa `extraer` (primera del pipeline, `src/extraccion.py`) descarga cada fuente
remota a `data/aterrizaje/<pipeline_id>/` con un nombre fijo por fuente:

- Google Sheets se guarda como CSV; SharePoint, como el archivo original.
- Si el contenido no cambió, la huella es la misma: la ingesta incremental la omite
  y la frescura no la cuenta como dato nuevo.
- Reintentos automáticos ante límites de cuota (HTTP 429) y errores temporales (5xx).
- Si una descarga falla, el pipeline falla y alerta: nunca carga datos viejos
  creyendo que son nuevos.

Prueba manual de las descargas: `python -m src.extraccion`.

## 5. Encabezados distintos entre fuentes

Cuando las fuentes usan plantillas distintas (p. ej. un año con otros encabezados),
el esquema las unifica sin código:

```yaml
esquema:
  columnas:
    - nombre: "clinica"
      tipo: "texto"
      alias: ["Clínica", "Centro"]          # cualquiera de los dos encabezados
    - nombre: "fecha"
      tipo: "fecha"
      alias: ["Fecha", "Fecha y Hora"]
      formato: ["%d/%m/%Y", "%d/%m/%Y %H:%M"]  # día/mes; se prueban en orden
    - nombre: "incidencia_clinica"
      tipo: "booleano"
      alias: ["Incidencias en Clínica*"]    # * = encabezados largos
    - nombre: "peso_kg"
      tipo: "entero"
      obligatoria: false
      puede_faltar: true                    # hay fuentes que no la traen: queda vacía
```

- Los encabezados se comparan sin tildes, mayúsculas, espacios repetidos ni guiones bajos.
- Si dos encabezados de una fuente corresponden a la misma columna, o falta una columna
  que no puede faltar, la ejecución falla y dice cuál: nunca carga datos mal ubicados.
- Sin `formato`, una fecha como `05/03/2025` se interpreta como mes/día: declárelo
  siempre que la fuente use día/mes.

Ejemplo completo: `pipelines/anestesia/config.yaml`.

