# Seudonimización de datos personales

## 1. Por qué

`numero_historia` identifica a un paciente: es un dato personal sensible
(Ley 1581 de 2012). Para analítica no hace falta saber **quién** es el paciente,
solo poder contar y cruzar sus procedimientos. Por eso se guarda un **seudónimo**
en lugar del valor en claro.

## 2. Cómo funciona

```
seudonimo = HMAC-SHA256(clave_secreta, valor.strip())   # 64 caracteres hex
```

- **Dónde:** en la consolidación, apenas se leen las fuentes. Ningún archivo
  intermedio (`data/processed`, `data/rejected`), ni `etl_rechazos`, ni la tabla
  destino, ni la capa Gold guardan el valor en claro.
- **Determinista:** el mismo número produce siempre el mismo seudónimo. La clave
  de negocio, los duplicados, el UPSERT y los cruces siguen funcionando.
- **No reversible:** sin la clave no se puede recuperar el valor ni recalcularlo
  por fuerza bruta (a diferencia de un SHA-256 simple sobre números de pocos dígitos).
- **Fallo explícito:** si hay columnas seudonimizadas y falta la clave, el pipeline
  falla antes de leer datos. Nunca carga valores en claro por error.

Lo que **no** cubre: los archivos originales de `raw/` y `data/archivo/` siguen
en claro, porque son la fuente. Restrinja el acceso a esas carpetas.

## 3. Configuración

En el esquema de `config.yaml`:

```yaml
- nombre: "numero_historia"
  tipo: "texto"
  seudonimizar: true
  longitud_max: 64          # obligatorio >= 64 (largo del seudónimo)
```

- Solo columnas de tipo `texto`. La columna de la tabla debe admitir 64
  caracteres (migración `V008`).
- No se admiten reglas `patron` ni `valores_permitidos` sobre esa columna: la
  validación ocurre después de seudonimizar.
- Variable de la clave: `ETL_SEUDONIMIZACION_SECRET` (al menos 32 caracteres).
  Para usar otra por pipeline:
  ```yaml
  seudonimizacion:
    clave_env: "MI_PROYECTO_SEUDONIMIZACION_SECRET"
  ```

## 4. La clave

- Se genera **una sola vez**: `python -c "import secrets; print(secrets.token_hex(32))"`.
- Va en `.env` (local) y en la Variable de Airflow `ETL_SEUDONIMIZACION_SECRET`
  (Airflow oculta su valor porque el nombre contiene `SECRET`).
- Guárdela también en un gestor de secretos. **Si se pierde o se cambia**, los
  datos nuevos tendrán seudónimos distintos a los ya cargados y el mismo
  paciente aparecerá como dos.
- Nunca va en el YAML, en el código ni en el repositorio.

## 5. Conversión única de datos existentes

Los datos cargados antes de activar la seudonimización se convierten una vez,
como administrador y **con un respaldo previo** (la conversión no se puede deshacer):

```bash
python -m src.migrar                    # V008: amplía la columna a 64
python -m src.seudonimizacion --convertir
python -m src.transformar --full-refresh
```

- Convierte la tabla destino y el historial `etl_rechazos` en una sola transacción.
- Es idempotente: los valores que ya son seudónimos no se tocan.
- `--full-refresh` reconstruye la capa Gold, porque las claves de los hechos
  dependen del número de historia.
