# Sistema de Gestión de Restaurante (SGR) — Versión Django

Aplicación web para la gestión integral de restaurantes pequeños y medianos, desarrollada como proyecto universitario de la materia **Administración de Bases de Datos (UTEQ)**. Centraliza operación, control de roles, inventario, reservas, facturación, reportes y configuración visual sobre **PostgreSQL 16**, delegando la lógica crítica de integridad y negocio a procedimientos almacenados, funciones, cursores, vistas y disparadores de la base de datos.

---

## 1. Objetivo general

Eliminar el control manual disperso (comandas en papel, hojas de cálculo y reservas en cuaderno) mediante una aplicación web centralizada donde **PostgreSQL 16 es la fuente de verdad**, y **Django 6.1** actúa como capa de presentación, autenticación por sesión, control de acceso por roles y orquestación segura de consultas parametrizadas.

---

## 2. Funcionalidades principales

- **Landing pública dinámica (`/`)**: generada desde las tablas `configuracion` y `landing_modulo` (textos, paleta de colores, logotipo, imagen principal, tarjetas de módulos visibles y datos de contacto).
- **Seguridad y acceso propio (`/login/`, `/logout/`, `/panel/`)**: autenticación contra `usuario` usando `bcrypt`, regeneración de clave de sesión (`cycle_key()`), protección CSRF obligatoria, cookies `HttpOnly` + `SameSite=Lax`, cabeceras `no-store` y páginas de error `403` / `404` recuperables.
- **Clientes (`/clientes/`)**: registro vía `sp_registrar_cliente`, clasificación automática vía `fn_clasificar_cliente`, búsqueda, edición y control de cédula única de 10 dígitos.
- **Mesas (`/mesas/`)**: mapa en tiempo real desde `vw_estado_mesas`, filtros por estado, creación/edición, cambio rápido de estado respetando pedidos abiertos y reservas activas (`fn_mesa_disponible`).
- **Menú y Categorías (`/menu/`, `/menu/categorias/`)**: catálogo por categorías con fotografías estáticas, validación de precio mayor a cero, baja lógica (`activo`) y protección ante claves foráneas (`ON DELETE RESTRICT`).
- **Pedidos (`/pedidos/`)**: toma de pedidos tipo POS en mesa o para llevar mediante `sp_abrir_pedido` + `sp_agregar_item_pedido`, edición y cancelación (`sp_cancelar_pedido`) restringidas al estado `pendiente`, entrega (`listo -> entregado`) y línea de tiempo desde `historial_estado_pedido`.
- **Pantalla de Cocina (`/cocina/`)**: tablero Kanban sincronizado cada 3 segundos (`/cocina/json/`) desde `vw_pedidos_cocina` y `cur_pedidos_demorados`, con avance por rol mediante `sp_avanzar_estado_pedido` y descuento automático de inventario vía trigger.
- **Facturación (`/facturacion/`)**: pedidos entregados sin factura mediante `cur_pedidos_sin_factura()`, desglose tributario parametrizado con `fn_desglose_pedido(pedido_id, iva)` y emisión con `sp_generar_factura` y liberación automática de mesa.
- **Usuarios y Roles (`/usuarios/`)**: CRUD de cuentas (`persona` + `usuario`) con contraseñas `bcrypt` (10 rondas), restablecimiento de clave, baja lógica y bloqueo de eliminación cuando existe historial operativo.
- **Administración, Configuración y Catálogos (`/administracion/configuracion/`, `/administracion/catalogos/`)**: edición por grupos (`general`, `landing`, `contacto`, `apariencia`, `parametros`), subida segura de imágenes (`PNG/JPG/WEBP <= 2 MB` con Pillow), administración de `landing_modulo`, ingredientes, recetas (`plato_ingrediente`) y días especiales (`dia_especial`).
- **Inventario y Cierre Diario (`/inventario/`)**: existencias con `fn_nivel_stock`, alertas de `vw_stock_critico` y `alerta_stock`, lista sugerida `cur_ingredientes_criticos()`, proyección `cur_proyeccion_stock(dias)`, reposición vía `sp_reponer_ingrediente`, detalle de movimientos y consolidación diaria mediante `sp_cierre_diario`.
- **Reservas (`/reservas/`)**: consulta y filtros, verificación de disponibilidad con `fn_mesa_disponible`, creación con `sp_crear_reserva`, registro de asistencia o cancelación con `sp_registrar_asistencia` y cierre en lote con `cur_cerrar_reservas_vencidas()`.
- **Reportes y Analítica (`/reportes/`)**: indicadores reales del período, promedios por día de semana (`cur_promedio_ventas_dia_semana`), platos más vendidos (`fn_platos_mas_vendidos`), tiempo promedio de cocina (`fn_tiempo_preparacion`), uso de mesas, inventario y **4 gráficos con Chart.js** alimentados directamente desde PostgreSQL.
- **Verificación técnica (`/salud/`)**: diagnóstico de conexión PostgreSQL, tablas y conteo de los 50 elementos programables (habilitado únicamente con `DJANGO_DEBUG=True`).

---

## 3. Tecnologías y versiones verificadas

| Capa | Tecnología | Versión real en el proyecto |
|---|---|---|
| Lenguaje | Python | `3.14.10` |
| Framework backend | Django | `6.1.4` |
| Controlador PostgreSQL | `psycopg[binary]` | `3.3.10` |
| Cifrado de contraseñas | `bcrypt` | `5.1.0` |
| Variables de entorno | `python-dotenv` | `1.2.4` |
| Validación de imágenes | `Pillow` | `13.0.0` |
| Servidor ASGI/utilidades | `asgiref`, `sqlparse`, `tzdata` | `3.14.0`, `0.6.1`, `2026.6` |
| Base de datos | PostgreSQL (Docker) | `16` (`postgres:16-alpine`) |
| Estilos e íconos | Bootstrap + Bootstrap Icons (CDN) | `5.3.3` / `1.11.3` |
| Gráficos | Chart.js (CDN) | `4.4.3` |
| Tipografía | Google Fonts `Poppins` | Pesos `400, 500, 600, 700` |

*Nota: No se utilizan `django.contrib.auth`, `django.contrib.admin`, ORM migrado sobre tablas de negocio, React ni frameworks JS.*

---

## 4. Arquitectura y organización de carpetas

```text
django_app/
├─ manage.py
├─ requirements.txt
├─ .env.example              # Plantilla de variables de entorno (no subir .env)
├─ README.md
├─ restaurante_web/          # Configuración central (settings.py, urls.py, wsgi.py, asgi.py)
├─ nucleo/                   # Auth propia, middleware, decoradores, db.py, configuracion.py, landing/login/panel/salud
├─ clientes/                 # CRUD clientes con sp_registrar_cliente y fn_clasificar_cliente
├─ mesas/                    # Mapa en tiempo real y control de estados
├─ menu/                     # Platos y categorías con baja lógica
├─ pedidos/                  # Pedidos POS, detalle y tablero de Cocina (/cocina/)
├─ facturacion/              # Cobro de pedidos y comprobantes
├─ usuarios/                 # Administración de usuarios, roles y claves bcrypt
├─ administracion/           # Configuración dinámica, tarjetas landing y catálogos
├─ inventario/               # Existencias, reposición y cierre diario
├─ reservas/                 # Disponibilidad, creación y asistencia de reservas
├─ reportes/                 # Vistas analíticas y gráficos Chart.js
├─ templates/                # Plantillas HTML5 organizadas por aplicación + base.html
├─ static/                   # CSS (css/tema.css), JS (js/app.js) e imágenes (img/)
├─ media/                    # Archivos subidos desde configuración (fuera de Git)
├─ tests/                    # Suite automatizada por fases (test_fase0.py .. test_fase5.py)
└─ docs/                     # Documentación técnica (guion_demo.md, arquitectura.md)
```

---

## 5. Requisitos previos

1. **Windows 10/11** con **PowerShell**.
2. **Python 3.14** instalado (`python --version`).
3. **Docker Desktop** con el servicio activo para levantar **PostgreSQL 16**.
4. **PostgreSQL inicializado** con los scripts SQL de la carpeta raíz `database/` (tablas base, datos históricos, `database/programables/` y `database/cambios/01_configuracion_sistema.sql`).

---

## 6. Instalación y ejecución paso a paso (PowerShell)

Ejecuta **un comando por paso**:

1. Levantar el contenedor PostgreSQL 16 desde la carpeta raíz del repositorio:
```powershell
docker compose up -d db
```

2. Ir a la carpeta de la aplicación Django:
```powershell
cd django_app
```

3. Crear el entorno virtual (si aún no existe):
```powershell
python -m venv .venv
```

4. Activar el entorno virtual:
```powershell
.\.venv\Scripts\Activate.ps1
```

5. Instalar las dependencias exactas del proyecto:
```powershell
pip install -r requirements.txt
```

6. Crear el archivo `.env` a partir de la plantilla (y completar tus valores locales sin subir `.env` a Git):
```powershell
Copy-Item .env.example .env
```

7. Verificar qué variables deben definirse en `.env` (referencia en `.env.example`, **sin incluir secretos reales aquí**):
   - `DJANGO_SECRET_KEY`: clave secreta larga y aleatoria.
   - `DJANGO_DEBUG`: `True` en desarrollo local, `False` en producción.
   - `DJANGO_ALLOWED_HOSTS`: `127.0.0.1,localhost` (o tu host de despliegue).
   - `MOSTRAR_CUENTAS_PRUEBA`: `false` por defecto (`true` solo si deseas botones de selección rápida en `/login/`).
   - Conexión PostgreSQL Docker local: `DB_HOST=127.0.0.1`, `DB_PORT=5434`, `DB_DATABASE=restaurante`, `DB_USERNAME=restaurante_user`, `DB_PASSWORD=<tu_clave_local>`, `DB_SSLMODE=prefer`.
   - Conexión alternativa a Supabase (Session Pooler): comentar el bloque local en `.env` y completar `DB_HOST`, `DB_PORT=5432`, `DB_DATABASE=postgres`, `DB_USERNAME`, `DB_PASSWORD` y `DB_SSLMODE=require`.

8. Crear únicamente las tablas internas de Django (`django_session` y `django_migrations`) **solo si la base aún no las tiene** (los modelos de negocio usan `managed = False` y no se alteran):
```powershell
python manage.py migrate
```

9. Comprobar la integridad de la configuración Django:
```powershell
python manage.py check
```

10. Iniciar el servidor de desarrollo:
```powershell
python manage.py runserver
```

11. Acceso local en el navegador:
    - Aplicación y landing pública: `http://127.0.0.1:8000/`
    - Inicio de sesión: `http://127.0.0.1:8000/login/`
    - Diagnóstico PostgreSQL (solo con `DJANGO_DEBUG=True`): `http://127.0.0.1:8000/salud/`
    - Para probar desde otra tableta en la misma red local, inicia el servidor escuchando en todas las interfaces (agregando la IP en `DJANGO_ALLOWED_HOSTS`):
```powershell
python manage.py runserver 0.0.0.0:8000
```

---

## 7. Autenticación, roles y matriz de permisos

Las cuentas de demostración iniciales definidas en `database/02_datos_base.sql` corresponden a los cuatro roles del sistema (`admin`, `mesero1`, `cajero1`, `cocinero1`; las credenciales de prueba locales se consultan directamente en los scripts semilla del curso y deben cambiarse en cualquier entorno compartido).

| Módulo / Ruta | Administrador | Mesero | Cajero | Cocinero |
|---|---|---|---|---|
| Landing pública (`/`), Login (`/login/`), Panel (`/panel/`) | Sí | Sí | Sí | Sí |
| Usuarios (`/usuarios/`) | CRUD + claves | 403 | 403 | 403 |
| Clientes (`/clientes/`) | CRUD | CRUD | 403 | 403 |
| Mesas (`/mesas/`) | CRUD + estado | Ver y cambiar estado | 403 | 403 |
| Menú y Categorías (`/menu/`) | CRUD + activar | Solo consulta | 403 | Solo consulta |
| Pedidos (`/pedidos/`) | Todo | Crear, editar pendiente, cancelar pendiente, entregar | 403 | 403 |
| Cocina (`/cocina/`) | Ver y avanzar hasta entrega | Solo entregar (`listo -> entregado`) | 403 | `pendiente -> en_preparacion -> listo` |
| Facturación (`/facturacion/`) | Cobrar y ver | 403 | Cobrar y ver | 403 |
| Reservas (`/reservas/`) | Ver, crear y asistencia | Ver, crear y asistencia | 403 | 403 |
| Inventario y Cierre (`/inventario/`) | Ver, reponer y cierre | 403 | 403 | 403 |
| Reportes (`/reportes/`) | Ver todo + gráficos | 403 | 403 | 403 |
| Configuración y Catálogos (`/administracion/...`) | Todo | 403 | 403 | 403 |

*(Las rutas administrativas y módulos restringidos responden HTTP `403` en pantalla amable recuperable para peticiones normales o JSON estructurado en peticiones AJAX).*

---

## 8. Integración con PostgreSQL

Todos los modelos en `nucleo/models.py` declaran `managed = False`. Las operaciones críticas llaman directamente a los 50 elementos programables mediante consultas parametrizadas (`%s`) en `nucleo/db.py`:

- **Procedimientos (`CALL`)**: `sp_registrar_cliente`, `sp_abrir_pedido`, `sp_agregar_item_pedido`, `sp_avanzar_estado_pedido`, `sp_cancelar_pedido`, `sp_generar_factura`, `sp_reponer_ingrediente`, `sp_cierre_diario`, `sp_crear_reserva`, `sp_registrar_asistencia`.
- **Funciones escalares y de tabla (`SELECT` / `SELECT * FROM`)**: `fn_clasificar_cliente`, `fn_desglose_pedido`, `fn_mesa_disponible`, `fn_nivel_stock`, `fn_ventas_por_fecha`, `fn_platos_mas_vendidos`, `fn_tiempo_preparacion`, y los cursores `cur_pedidos_sin_factura`, `cur_pedidos_demorados`, `cur_ingredientes_criticos`, `cur_proyeccion_stock`, `cur_promedio_ventas_dia_semana`, `cur_uso_mesas`, `cur_platos_baja_rotacion`, `cur_cerrar_reservas_vencidas`.
- **Vistas (`vw_*`)**: `vw_pedidos_cocina`, `vw_estado_mesas`, `vw_stock_critico`, `vw_ventas_diarias`, `vw_ventas_forma_pago`, `vw_ventas_por_categoria`, `vw_ventas_por_hora`, `vw_ranking_platos`, `vw_facturacion_detallada`, `vw_reservas_cliente`.
- **Disparadores activos en PostgreSQL (`trg_*`)**: gestionan automáticamente el historial de estados (`trg_pedido_historial`), recálculo de totales (`trg_detalle_recalcular_total`), validación de ítems y stock (`trg_detalle_01_validar`, `trg_detalle_02_stock`), ocupación y liberación de mesas (`trg_pedido_ocupar_mesa`, `trg_factura_liberar_mesa`), descuento de inventario en cocina (`trg_pedido_descontar_inventario`) y alertas de stock (`trg_ingrediente_alerta_stock`).

---

## 9. Ejecución de pruebas automatizadas

Las pruebas de `tests/test_fase0.py` a `tests/test_fase5.py` ejecutan transacciones reales contra PostgreSQL y aplican rollback automático al finalizar para no ensuciar los datos de demostración. Desde `django_app/` con el entorno virtual activo:

```powershell
python manage.py check
```
```powershell
python tests\test_fase0.py
```
```powershell
python tests\test_fase1.py
```
```powershell
python tests\test_fase2.py
```
```powershell
python tests\test_fase3.py
```
```powershell
python tests\test_fase4.py
```
```powershell
python tests\test_fase5.py
```

---

## 10. Solución de problemas frecuentes

- **Error de conexión al puerto `5434` (`Connection refused`):** verifica con `docker ps` que el contenedor `restaurante_db` esté activo y saludable (`healthy`) y que `.env` tenga `DB_PORT=5434` (o `5432` si usas Supabase).
- **`/salud/` devuelve 404:** es el comportamiento intencional cuando `DJANGO_DEBUG=False` en `.env`. Activa `DJANGO_DEBUG=True` solo en entorno local de desarrollo.
- **No se ven imágenes subidas en `Configuración` (`/media/...`):** asegúrate de tener `DJANGO_DEBUG=True` cuando ejecutes `runserver`, ya que `restaurante_web/urls.py` sirve `MEDIA_URL` únicamente en modo desarrollo.
- **Error `CSRF` en peticiones AJAX de cocina:** no elimines `#form-csrf-cocina` ni modifiques el encabezado `X-CSRFToken`; recarga la página si la sesión expiró.
- **Error al intentar eliminar un usuario, cliente, plato o mesa con registros asociados:** es intencional por `ON DELETE RESTRICT` (`SQLSTATE 23503`). La aplicación captura la restricción y sugiere usar la baja lógica (**Desactivar**).

---

## 11. Estado final del proyecto y limitaciones conocidas

- **Estado:** Fases 0 a 6 completadas y verificadas (conexión PostgreSQL, autenticación, maestros, pedidos/cocina/facturación, administración/configuración dinámica, inventario/reservas/reportes e integración visual responsive alineada a Figma).
- **Alcance de esquema:** las tablas base no contemplan columnas como observaciones en `reserva`, categoría en `ingrediente`, motivo en `movimiento_inventario` ni módulo de apertura/arqueo de caja independiente (`caja` / `movimiento_caja`); la aplicación respeta estrictamente el esquema PostgreSQL existente sin inventar campos ni datos simulados.
- **Despliegue productivo:** configurado para pruebas locales con `runserver` (`DEBUG=True`) y preparado por `.env` para apuntar a PostgreSQL gestionado (por ejemplo Supabase Session Pooler con `DB_SSLMODE=require`), requiriendo servidor WSGI (como Gunicorn/Waitress) y servidor de estáticos/media si se publica en producción.
