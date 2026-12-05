"""
Tipos de fuente y lectura de archivos.

Cada fuente de config.yaml declara su `tipo` (por defecto `csv`):

    fuentes:
      - nombre: "Hospital 1"            # CSV en raw/
        archivo: "hospital_1.csv"
      - nombre: "Hospital 4"            # Excel en raw/
        tipo: excel
        archivo: "hospital_4.xlsx"
        hoja: "Cirugias"                # opcional (por defecto, la primera)
      - nombre: "Hospital 5"            # Google Sheets (se descarga)
        tipo: google_sheets
        hoja_id: "1AbC...xyz"           # el id de la URL de la hoja
        pestana: "Datos"                # opcional (por defecto, la primera)
      - nombre: "Hospital 6"            # SharePoint u OneDrive (se descarga)
        tipo: sharepoint
        sitio: "contoso.sharepoint.com/sites/clinica"
        ruta: "Reportes/cirugias.xlsx"  # dentro de la biblioteca de documentos
        biblioteca: "Documentos"        # opcional (por defecto, la principal)
        hoja: "Cirugias"                # opcional, si es Excel

Las fuentes remotas (google_sheets, sharepoint) las descarga la etapa `extraer`
(src/extraccion.py) a la carpeta de aterrizaje; desde ahí siguen el mismo camino
que un archivo local: huella SHA-256, ingesta incremental, Bronze, validación...
"""

from pathlib import Path

import pandas as pd

TIPOS_LOCALES = {"csv", "excel"}
TIPOS_REMOTOS = {"google_sheets", "sharepoint"}
TIPOS = TIPOS_LOCALES | TIPOS_REMOTOS

EXTENSIONES_EXCEL = {".xlsx", ".xlsm"}  # .xls (Excel 97-2003) no: guárdelo como .xlsx
EXTENSIONES_LEGIBLES = {".csv", *EXTENSIONES_EXCEL}

OBLIGATORIOS_REMOTOS = {"google_sheets": ("hoja_id",), "sharepoint": ("sitio", "ruta")}


def tipo_de(fuente: dict) -> str:
    return fuente.get("tipo", "csv")


def es_remota(fuente: dict) -> bool:
    return tipo_de(fuente) in TIPOS_REMOTOS


def validar_fuente(fuente: dict) -> None:
    nombre = fuente.get("nombre", "?")
    tipo = tipo_de(fuente)

    if tipo not in TIPOS:
        raise ValueError(
            f"La fuente '{nombre}' tiene un tipo inválido: {tipo!r}. Use {sorted(TIPOS)}."
        )

    excluir = fuente.get("excluir_columnas")
    if excluir is not None:
        if tipo != "google_sheets":
            raise ValueError(
                f"La fuente '{nombre}': 'excluir_columnas' solo se admite en google_sheets "
                "(se aplica al descargar, antes de escribir nada en disco)."
            )
        if not isinstance(excluir, list) or not all(isinstance(c, str) and c for c in excluir):
            raise ValueError(f"La fuente '{nombre}': 'excluir_columnas' debe ser una lista.")

    if tipo in TIPOS_REMOTOS:
        faltantes = [c for c in OBLIGATORIOS_REMOTOS[tipo] if not fuente.get(c)]
        if faltantes:
            raise ValueError(f"La fuente '{nombre}' ({tipo}) necesita: {', '.join(faltantes)}.")
        if "archivo" in fuente or "patron" in fuente:
            raise ValueError(
                f"La fuente '{nombre}' ({tipo}) se descarga: no use 'archivo' ni 'patron'."
            )
        if tipo == "sharepoint" and Path(fuente["ruta"]).suffix.lower() not in EXTENSIONES_LEGIBLES:
            raise ValueError(
                f"La fuente '{nombre}': solo se admiten archivos {sorted(EXTENSIONES_LEGIBLES)}."
            )
        return

    if ("archivo" in fuente) == ("patron" in fuente):
        raise ValueError(f"La fuente '{nombre}' debe definir 'archivo' o 'patron' (solo uno).")


def nombre_aterrizaje(fuente: dict) -> str:
    """Nombre fijo del archivo descargado de una fuente remota."""

    from src.bronze import nombre_seguro

    base = nombre_seguro(fuente["nombre"])

    if tipo_de(fuente) == "google_sheets":
        return f"{base}.csv"

    return f"{base}{Path(fuente['ruta']).suffix.lower()}"


def leer_tabla(ruta: Path, fuente: dict | None = None, dtype=str, texto_literal: bool = False):
    """
    Lee un CSV o un Excel a un DataFrame.

    texto_literal=True: todo como texto y sin interpretar vacíos (copia fiel para Bronze).
    """

    opciones = {"dtype": dtype}
    if texto_literal:
        opciones.update(dtype=str, keep_default_na=False, na_filter=False)

    if ruta.suffix.lower() in EXTENSIONES_EXCEL:
        hoja = (fuente or {}).get("hoja", 0)
        return pd.read_excel(ruta, sheet_name=hoja, engine="openpyxl", **opciones)

    return pd.read_csv(ruta, encoding="utf-8-sig", **opciones)
