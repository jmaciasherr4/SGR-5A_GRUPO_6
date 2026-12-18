#!/bin/sh
# ============================================================================
# 99_cargar_programables.sh
# La imagen oficial de PostgreSQL solo ejecuta al crear la base los archivos
# .sql/.sh que están directamente en /docker-entrypoint-initdb.d (no en
# subcarpetas). Este script, que corre después de 01, 02 y 03 (orden alfabético),
# carga el resto en el orden correcto:
#   1) cambios/01_configuracion_sistema.sql  (tablas de configuración)
#   2) programables/00_preparacion.sql       (tablas auxiliares y datos de prueba)
#   3) programables/01..05                   (50 elementos programables)
#   4) programables/07_correcciones.sql      (correcciones de 3 disparadores)
#   5) cambios/02_mejoras_docente.sql        (correo del cliente, pagos mixtos, parámetros)
# NO carga 06_pruebas.sql: son pruebas manuales que modifican datos.
# Solo se ejecuta cuando el volumen de PostgreSQL está vacío (primer arranque).
# ============================================================================
set -e

DIR="${SQL_DIR:-/docker-entrypoint-initdb.d}"

cargar() {
    echo ">> Cargando $1"
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -f "$DIR/$1"
}

cargar cambios/01_configuracion_sistema.sql
cargar programables/00_preparacion.sql
cargar programables/01_funciones.sql
cargar programables/02_disparadores.sql
cargar programables/03_cursores.sql
cargar programables/04_vistas.sql
cargar programables/05_procedimientos.sql
cargar programables/07_correcciones.sql
cargar cambios/02_mejoras_docente.sql
cargar cambios/03_desglose_iva_incluido.sql

echo ">> Elementos programables y configuración cargados."
