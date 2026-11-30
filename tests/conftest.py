import os

# Clave de seudonimización solo para pruebas (los datos de prueba no son reales).
# Las pruebas de integración la heredan en los subprocesos.
CLAVE_DE_PRUEBA = "clave-de-prueba-solo-para-tests-0123456789"

os.environ.setdefault("ETL_SEUDONIMIZACION_SECRET", CLAVE_DE_PRUEBA)
