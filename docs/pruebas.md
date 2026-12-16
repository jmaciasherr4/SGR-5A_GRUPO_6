# Plan y Registro de Pruebas Automatizadas (Versión Django)

Materia: **Administración de Bases de Datos (UTEQ)**  
Proyecto: **Sistema Web de Gestión de Restaurante**

Las pruebas automatizadas del proyecto residen en `django_app/tests/` y ejecutan casos reales de extremo a extremo contra **PostgreSQL 16**, encapsulando las mutaciones en transacciones con rollback automático para preservar los datos base y de demostración. Las cuentas de prueba locales emplean la credencial semilla definida en [`database/02_datos_base.sql`](../database/02_datos_base.sql).

---

## 1. Suite de Pruebas Automatizadas en `django_app/tests/`

| Suite | Archivo | Cobertura principal verificada | Estado |
|---|---|---|---|
| **Fase 0** | [`django_app/tests/test_fase0.py`](../django_app/tests/test_fase0.py) | Modelos `managed=False` (`Plato`, `Pedido`, `Factura`), verificación `bcrypt.checkpw` sobre hashes `pgcrypto`, `CALL sp_abrir_pedido` con `fetchone()` y rollback, `fn_clasificar_cliente`, cursores `cur_*`, vistas `vw_*` y endpoint `/salud/` (`DEBUG=True` vs `DEBUG=False`). | **APROBADA** |
| **Fase 1** | [`django_app/tests/test_fase1.py`](../django_app/tests/test_fase1.py) | Validación estricta de colores HEX (`^#[0-9a-fA-F]{6}$`), landing pública dinámica desde `configuracion` y `landing_modulo`, control de `MOSTRAR_CUENTAS_PRUEBA`, rechazo de credenciales inválidas, redirección anónima a `/login/`, `cycle_key()`, cabeceras `no-store`, error 403/404 recuperable, cierre de sesión solo por `POST` con CSRF y matriz de roles. | **APROBADA** |
| **Fase 2** | [`django_app/tests/test_fase2.py`](../django_app/tests/test_fase2.py) | **Clientes** (`sp_registrar_cliente`, `fn_clasificar_cliente`, cédula única de 10 dígitos, edición, búsqueda y FK); **Mesas** (`vw_estado_mesas`, número único, capacidad > 0, prioridad de pedidos/reservas activos frente a liberación manual y permisos); **Menú** (categorías, precio > 0, baja lógica, atributo `aria-label` y protección FK). | **APROBADA** |
| **Fase 3** | [`django_app/tests/test_fase3.py`](../django_app/tests/test_fase3.py) | Creación de pedidos con `sp_abrir_pedido` y `sp_agregar_item_pedido`, totales calculados por trigger en PostgreSQL sin duplicar `historial_estado_pedido`, edición/cancelación restringida a `pendiente` (`sp_cancelar_pedido`), tablero de cocina (`/cocina/` y `/cocina/json/`), avance de estado por rol (`cocinero` vs `mesero`), rechazo por falta de stock sin avanzar estado, y facturación con `cur_pedidos_sin_factura`, `fn_desglose_pedido` y `sp_generar_factura`. | **APROBADA** |
| **Fase 4** | [`django_app/tests/test_fase4.py`](../django_app/tests/test_fase4.py) | Acceso estricto de `administrador` en `/administracion/*` y `/usuarios/*`, configuración por grupos, subida validada de imágenes con Pillow (`PNG/JPG/WEBP <= 2 MB`), reflejo en landing/login/panel/cocina/facturación, CRUD de `landing_modulo`, CRUD de usuarios con `bcrypt` (10 rondas), restablecimiento de clave, baja lógica, bloqueo FK y catálogos (`ingrediente`, `plato_ingrediente`, `dia_especial`). | **APROBADA** |
| **Fase 5** | [`django_app/tests/test_fase5.py`](../django_app/tests/test_fase5.py) | **Inventario** (`fn_nivel_stock`, `vw_stock_critico`, movimientos, reposición vía `sp_reponer_ingrediente`, cierre diario vía `sp_cierre_diario`); **Reservas** (`fn_mesa_disponible`, `sp_crear_reserva`, rechazo de conflictos/capacidad/fechas pasadas y `sp_registrar_asistencia`); **Reportes** (indicadores reales, `cur_promedio_ventas_dia_semana`, filtros y JSON para Chart.js). | **APROBADA** |

---

## 2. Verificación de Integridad y Objetos SQL

| Script | Propósito | Ubicación |
|---|---|---|
| **Pruebas de los 50 programables** | Ejecución bloque a bloque de las 10 funciones, 10 vistas, 10 triggers, 10 cursores y 10 procedimientos directamente en PostgreSQL | [`database/programables/06_pruebas.sql`](../database/programables/06_pruebas.sql) |
| **Consultas de verificación integral** | Comprobación de tablas, índices, usuarios, integridad contable de pedidos/facturas y trazabilidad de estados en DBeaver/`psql` | [`database/verificacion/verificacion.sql`](../database/verificacion/verificacion.sql) |

---

## 3. Comandos de ejecución rápida

Desde `django_app/` con el entorno virtual activo:

```powershell
.\.venv\Scripts\python.exe manage.py check
```
```powershell
.\.venv\Scripts\python.exe tests\test_fase0.py
```
```powershell
.\.venv\Scripts\python.exe tests\test_fase1.py
```
```powershell
.\.venv\Scripts\python.exe tests\test_fase2.py
```
```powershell
.\.venv\Scripts\python.exe tests\test_fase3.py
```
```powershell
.\.venv\Scripts\python.exe tests\test_fase4.py
```
```powershell
.\.venv\Scripts\python.exe tests\test_fase5.py
```
