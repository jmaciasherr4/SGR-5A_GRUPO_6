# Guion de Demostración en Vivo — Sistema de Gestión de Restaurante (SGR)

**Duración estimada total:** 10 a 12 minutos (con variante compacta de 6 minutos marcada con `*`).
**Audiencia:** Docente de Administración de Bases de Datos (UTEQ).
**Objetivo de la presentación:** demostrar en vivo que la aplicación web en **Django 6.1** opera conectada en tiempo real a **PostgreSQL 16**, haciendo uso real de sus **procedimientos almacenados, funciones, cursores, vistas y disparadores** sin duplicar lógica de negocio en Python.

---

## Preparación previa antes de exponer

1. Comprobar que el contenedor Docker `restaurante_db` está corriendo en el puerto `5434` (`docker ps`).
2. Tener abierto **DBeaver** conectado a la base `restaurante` (`127.0.0.1:5434`) para mostrar los resultados directamente en PostgreSQL cuando corresponda.
3. Tener abierto el servidor Django desde `django_app/` (`python manage.py runserver`) y el navegador en `http://127.0.0.1:8000/`.

---

## Recorrido y tiempos recomendados

| Tramo | Sección | Tiempo aprox. |
|---|---|---|
| 1 | Introducción, tecnologías y arquitectura general | 1 min |
| 2 | Landing dinámica, login y permisos por rol | 1 min 30 s |
| 3 | Panel principal y Verificación `/salud/` | 1 min |
| 4 | Maestros: Clientes, Mesas y Menú/Categorías | 1 min 30 s |
| 5 | Flujo completo: Pedido → Cocina → Facturación (en vivo) | 3 min |
| 6 | Usuarios, Configuración dinámica e Inventario/Cierre | 1 min 30 s |
| 7 | Reservas, Reportes con Chart.js y cierre técnico | 1 min 30 s |

---

## 1. Introducción, tecnologías y arquitectura (1 min) `*`

- **Qué explicar al ingeniero:**
  - *"El proyecto resuelve la gestión integral de un restaurante pequeño o mediano. Antes las reservas iban en cuaderno, los pedidos en papel y las ventas e inventario en hojas aparte; aquí todo queda centralizado en PostgreSQL 16."*
  - **Stack:** Backend en Python 3.14 y Django 6.1.4 con `psycopg 3`, plantillas HTML5 + Bootstrap 5.3 + JavaScript puro y Chart.js para analítica.
  - **Regla arquitectónica clave:** *"Los modelos de Django tienen `managed = False`. Django no inventa ni altera las 20 tablas de PostgreSQL: todas las operaciones de negocio llaman directamente a los 50 elementos programables mediante consultas SQL parametrizadas en `nucleo/db.py`."*

---

## 2. Landing pública, Login y Control de Acceso (1 min 30 s) `*`

- **Qué hace:** Muestra la portada pública alimentada desde PostgreSQL y autentica por sesión propia contra la tabla `usuario` con contraseñas `bcrypt`.
- **Qué mostrar en pantalla:**
  1. En `/`: señalar el título, eslogan, colores y las tarjetas de módulos generadas desde `configuracion` y `landing_modulo`.
  2. Pulsar **Ingresar** → abrir `/login/` e iniciar sesión primero con **`admin`** (rol Administrador).
  3. *(Opcional en vivo o con `mesero1`)*: mostrar que el menú lateral cambia según el rol y que al intentar entrar manualmente a una URL restringida (ej. `/usuarios/` como `mesero1` o `/pedidos/` como `cajero1`) el sistema devuelve **HTTP 403 Acceso denegado** sin romper la sesión, con botón funcional para regresar al panel o cerrar sesión.
- **Explicación oral:** *"No usamos `django.contrib.auth`; validamos contra la tabla `usuario` del esquema del curso con `bcrypt.checkpw`, compatible con los hashes `$2a$` generados con `pgcrypto`, regeneramos la clave de sesión con `cycle_key()` y protegemos todos los formularios POST con token CSRF."*

---

## 3. Panel Principal y Verificación `/salud/` (1 min)

- **Qué hace:** Resume el estado actual del restaurante y comprueba que los 50 elementos programables están activos en PostgreSQL.
- **Qué mostrar en pantalla:**
  1. En `/panel/`: mostrar los **4 indicadores en vivo**: Pedidos activos (`vw_pedidos_cocina`), Ventas de hoy (`fn_ventas_por_fecha`), Mesas libres/ocupadas (`vw_estado_mesas`) e Ingredientes en riesgo (`vw_stock_critico`), además de los accesos rápidos filtrados por rol.
  2. Abrir `/salud/` (`DJANGO_DEBUG=True`): mostrar la versión de PostgreSQL 16, los conteos reales de platos, pedidos y facturas, y el bloque de verificación de **10 funciones, 10 cursores, 10 procedimientos, 10 vistas y 10 disparadores habilitados**.
- **Explicación oral:** *"`/salud/` nos garantiza antes de cada prueba que estamos conectados al contenedor Docker correcto y que ninguno de los 50 elementos programables falta o está deshabilitado."*

---

## 4. Maestros: Clientes, Mesas y Menú (1 min 30 s)

### 4.1 Clientes (`/clientes/`)
- **Qué hace:** Registra, busca, edita y clasifica clientes.
- **Operación práctica:** Registrar un cliente nuevo con cédula válida de 10 dígitos (mostrar que rechaza cédula duplicada o inválida) y señalar la columna **Categoría** (*Nuevo / Regular / Frecuente*).
- **Explicación oral:** *"El alta llama al procedimiento `sp_registrar_cliente` y la clasificación no se guarda ni calcula en Python: proviene directamente de `fn_clasificar_cliente` según sus reservas cumplidas."*

### 4.2 Mesas (`/mesas/`)
- **Qué hace:** Muestra el mapa por zonas (*Salón Principal*, *Terraza*) y permite cambios rápidos de estado.
- **Operación práctica:** Seleccionar una mesa **libre** y señalar el panel derecho; explicar que si una mesa tiene pedido activo o reserva próxima, Django y PostgreSQL impiden liberarla manualmente.
- **Explicación oral:** *"El mapa lee la vista `vw_estado_mesas`, donde vemos de inmediato si la mesa tiene un pedido abierto o una próxima reserva."*

### 4.3 Menú y Categorías (`/menu/`, `/menu/categorias/`)
- **Qué hace:** Administra categorías y platos con precio validado (> $0.00) y baja lógica (`activo`).
- **Operación práctica:** Mostrar el botón **Desactivar/Activar** en un plato e intentar eliminar un plato que ya aparezca en pedidos históricos para mostrar el control de `ON DELETE RESTRICT` (no lo borra, sugiere desactivarlo).

---

## 5. Flujo operativo completo en vivo: Pedido → Cocina → Facturación (3 min) `*`

> **Este es el núcleo de la demostración.** En este tramo se muestran los **3 elementos programables destacados en vivo** junto con DBeaver: **`vw_pedidos_cocina`**, **`trg_pedido_descontar_inventario`** y **`sp_generar_factura`**.

### 5.1 Crear y editar Pedido (como `mesero1` en `/pedidos/`)
- **Qué hacer en pantalla:**
  1. Cerrar sesión como `admin` e iniciar sesión como **`mesero1`**.
  2. Ir a **Pedidos** → **Nuevo pedido** (`/pedidos/nuevo/`): elegir una mesa **Libre**, agregar 2 platos activos y pulsar **Enviar pedido**.
  3. En el **Detalle del pedido** (`/pedidos/<id>/`): señalar que el **total** fue calculado en PostgreSQL (`trg_detalle_recalcular_total`), el historial ya tiene 1 registro `pendiente` (`trg_pedido_historial`), y cambiar la cantidad de un plato para ver cómo PostgreSQL recalcula el total.
  4. Ir un segundo a **Mesas** (`/mesas/`) para mostrar que esa mesa pasó automáticamente a **Ocupada** (`trg_pedido_ocupar_mesa`).
- **Explicación oral:** *"Django no calcula totales ni cambia manualmente la mesa a ocupada: ejecuta `sp_abrir_pedido` y `sp_agregar_item_pedido` dentro de una transacción y los disparadores de PostgreSQL mantienen toda la consistencia."*

### 5.2 Tablero de Cocina en tiempo real (como `cocinero1` en `/cocina/`)
- **Qué hacer en pantalla:**
  1. Cerrar sesión e iniciar sesión como **`cocinero1`**.
  2. Entrar a **Cocina** (`/cocina/`): mostrar las columnas **Pendiente**, **En preparación** y **Listo**, el indicador `Sincronizado · HH:MM:SS` (polling cada 3 s vía `fetch` a `/cocina/json/`) y resaltar cualquier pedido marcado como `DEMORADO` según el parámetro de configuración.
  3. Pulsar **Preparar →** en el pedido recién creado: pasa a **En preparación**. *(Si un plato tuviera stock insuficiente en su receta, mostrar que `trg_pedido_descontar_inventario` bloquea la transición y devuelve el mensaje real de PostgreSQL dejando el pedido en Pendiente).*
  4. Pulsar **Marcar listo →**: pasa a **Listo**. Señalar que el cocinero no tiene botón para marcar entregado.
  5. *(Mostrar en DBeaver)*: consultar `SELECT * FROM vw_pedidos_cocina;` y `movimiento_inventario` para evidenciar la salida automática de ingredientes descontada por `trg_pedido_descontar_inventario`.

### 5.3 Entrega y Facturación (como `mesero1` y `cajero1`)
- **Qué hacer en pantalla:**
  1. Volver brevemente como **`mesero1`** en `/pedidos/` y pulsar **Entregar** en el pedido `listo` (y mostrar que ya no permite modificar ítems ni cancelar).
  2. Iniciar sesión como **`cajero1`** → entrar a **Facturación** (`/facturacion/`): mostrar el pedido en la tabla de pendientes alimentada por `cur_pedidos_sin_factura()`.
  3. Pulsar **Facturar** → revisar el desglose con IVA configurable (`fn_desglose_pedido`), elegir forma de pago (ej. *Tarjeta*) y pulsar **Emitir factura** (`CALL sp_generar_factura`).
  4. Mostrar el comprobante emitido (`vw_facturacion_detallada`) y comprobar que la mesa quedó **Libre** automáticamente (`trg_factura_liberar_mesa`).
  5. *(Mostrar en DBeaver)*: ejecutar la consulta sobre `factura` e `historial_estado_pedido` del pedido recién facturado para verificar la trazabilidad completa.

---

## 6. Usuarios, Configuración Dinámica e Inventario (1 min 30 s) `*`

*(Iniciar sesión nuevamente como **`admin`**).*

### 6.1 Usuarios (`/usuarios/`) y Catálogos (`/administracion/catalogos/`)
- **Qué mostrar:** Lista de personal con filtros por rol, formulario con vista previa y permisos por rol, y recordar que no permite desactivarse/eliminarse a sí mismo ni borrar usuarios con historial (`ON DELETE RESTRICT`). Mostrar brevemente la pestaña de Recetas (`plato_ingrediente`) en Catálogos.

### 6.2 Configuración dinámica del sistema (`/administracion/configuracion/`) `*`
- **Qué hace:** Permite al administrador personalizar textos, imágenes, colores, parámetros y tarjetas de la landing sin tocar código.
- **Operación práctica:** En la pestaña **General** o **Apariencia**, cambiar el **Color primario** o el título de portada, guardar y pulsar **Ver landing** para comprobar que el cambio se refleja al instante en la portada pública (`/`), en el login y en las variables CSS `--sgr-*` del panel.

### 6.3 Inventario y Cierre Diario (`/inventario/`)
- **Qué hace:** Controla existencias con `fn_nivel_stock`, alertas de `vw_stock_critico`, lista sugerida `cur_ingredientes_criticos()`, proyección `cur_proyeccion_stock(dias)`, reposiciones con `sp_reponer_ingrediente` y cierre de caja con `sp_cierre_diario`.
- **Operación práctica:** Seleccionar un ingrediente en riesgo, registrar una reposición y mostrar el nuevo movimiento `'entrada'` en su historial (`/inventario/<id>/`); luego mostrar el bloque de **Cierre diario** (`sp_cierre_diario`) y los cierres consolidados en `cierre_diario`.

---

## 7. Reservas, Reportes con Chart.js y Cierre (1 min 30 s)

### 7.1 Reservas (`/reservas/`)
- **Qué hace:** Verifica disponibilidad y gestiona reservas de mesa.
- **Operación práctica:** Elegir cliente, mesa, fecha futura y hora; pulsar **Verificar disponibilidad** (`fn_mesa_disponible`) y guardar con `sp_crear_reserva`. Mostrar los botones **Asistió / Cancelar** (`sp_registrar_asistencia`).

### 7.2 Reportes (`/reportes/`)
- **Qué hace:** Analítica real del restaurante con filtros de rango de fechas, estado y tipo.
- **Qué mostrar en pantalla:** La tarjeta degradada de ventas del período, los indicadores con `fn_ventas_por_fecha` y `fn_tiempo_preparacion`, las tablas de `fn_platos_mas_vendidos` y `cur_promedio_ventas_dia_semana()`, y los **4 gráficos interactivos en Chart.js** alimentados exclusivamente con datos reales de PostgreSQL.

### 7.3 Cierre de la exposición
- **Resumen final para el docente:**
  - *"Todo el sistema corre conectado en vivo a PostgreSQL 16 con 20 tablas, 50 elementos programables activos, control estricto de roles y CSRF, diseño adaptable a laptop y tableta, y 6 suites automatizadas de pruebas con rollback que validan cada módulo de punta a punta."*
