# Arquitectura del Sistema — SGR (Django + PostgreSQL 16)

Documento técnico basado en la implementación real de `django_app/` y el esquema de base de datos del repositorio.

---

## 1. Visión general de la arquitectura

El sistema adopta una arquitectura **en tres capas centrada en la base de datos**:

1. **Capa de Presentación (Cliente Web):** HTML5 renderizado en servidor mediante plantillas Django, estilizado con Bootstrap 5.3.3, Bootstrap Icons 1.11.3, `Poppins` y [static/css/tema.css](../static/css/tema.css). La interactividad ligera (sidebar responsive, visor POS, verificación de disponibilidad, polling cada 3 s en cocina y gráficos con Chart.js 4.4.3) utiliza JavaScript puro sin frameworks SPA.
2. **Capa de Aplicación (Django 6.1.4 / Python 3.14.10):** 11 aplicaciones independientes (`nucleo`, `clientes`, `mesas`, `menu`, `pedidos`, `facturacion`, `usuarios`, `administracion`, `inventario`, `reservas`, `reportes`) encargadas de autenticación por sesión propia, autorización por rol, protección CSRF, validación de formularios, manejo seguro de archivos con Pillow y orquestación de llamadas a PostgreSQL.
3. **Capa de Datos y Reglas de Negocio (PostgreSQL 16 en Docker):** fuente de verdad única con 16 tablas operativas, 2 tablas auxiliares (`alerta_stock`, `cierre_diario`), 2 tablas de configuración (`configuracion`, `landing_modulo`), 10 procedimientos (`sp_*`), 10 funciones (`fn_*`), 10 cursores (`cur_*`), 10 vistas (`vw_*`) y 10 disparadores (`trg_*`).

### Diagrama 1: Arquitectura general del sistema

```mermaid
flowchart TB
    Browser["Navegador Web (Laptop >=1280px / Tableta 768-1024px)"]
    Static["Bootstrap 5.3 + Bootstrap Icons + Chart.js + tema.css + app.js"]
    Django["Django 6.1.4 (restaurante_web)"]
    Middleware["UsuarioSesionMiddleware + CsrfViewMiddleware + SessionMiddleware"]
    Apps["Apps modulares (nucleo, clientes, mesas, menu, pedidos, facturacion, usuarios, administracion, inventario, reservas, reportes)"]
    DBLayer["nucleo/db.py (Consultas parametrizadas + transaction.atomic)"]
    Models["nucleo/models.py (20 modelos managed=False)"]
    PG["PostgreSQL 16 (Docker: restaurante_db, puerto 5434)"]
    Prog["Elementos programables (10 sp_*, 10 fn_*, 10 cur_*, 10 vw_*, 10 trg_*)"]

    Browser -->|"HTTP / HTTPS + CSRF + Cookies"| Django
    Browser -->|"CDN / /static/ /media/"| Static
    Django --> Middleware --> Apps
    Apps --> DBLayer
    Apps --> Models
    DBLayer -->|"psycopg 3 (SQL parametrizado)"| PG
    Models -->|"ORM solo lectura/edicion simple"| PG
    PG --> Prog
```

---

## 2. Separación de responsabilidades

### Responsabilidades de Django
- **Autenticación propia (`nucleo/auth.py`):** verifica usuarios activos (`activo=True`) con `bcrypt.checkpw` (compatible con hashes `$2a$` de `pgcrypto` y `$2b$` de 10 rondas), ejecuta `request.session.cycle_key()` y almacena `usuario_id` y `rol` en `django_session`.
- **Autorización por rol (`nucleo/decoradores.py`):** `@login_requerido` y `@roles_permitidos(...)` validan permisos en el servidor antes de ejecutar cualquier vista. Devuelven HTTP `403` (o JSON `401`/`403` en peticiones `XMLHttpRequest`).
- **Configuración dinámica (`nucleo/configuracion.py`):** lee `configuracion` y `landing_modulo` con caché en memoria invalidadas al guardar y validando colores HEX (`^#[0-9a-fA-F]{6}$`). Expone el *context processor* `configuracion_sitio` a todas las plantillas.
- **Validación de entrada y seguridad:** formularios Django (`forms.py`), subida de imágenes validada con Pillow (`ConfigImagenUploadForm`), autoescape en plantillas, protección CSRF (`CsrfViewMiddleware` + `csrf_error_view` para AJAX) y traducción amable de excepciones SQL (`extraer_mensaje_bd`).

### Responsabilidades de PostgreSQL
- **Integridad referencial:** claves foráneas `ON DELETE RESTRICT` (`SQLSTATE 23503`) y restricciones `CHECK` y `UNIQUE`.
- **Reglas transaccionales y de estado:** cálculo de totales en pedidos (`trg_detalle_recalcular_total`), trazabilidad de estados (`trg_pedido_historial`), bloqueo de cambios fuera de `pendiente` (`trg_detalle_01_validar`), verificación/descuento de stock (`trg_detalle_02_stock`, `trg_pedido_descontar_inventario`), ocupación/liberación de mesas (`trg_pedido_ocupar_mesa`, `trg_factura_liberar_mesa`), validación de facturas (`trg_factura_validar`) y generación de alertas (`trg_ingrediente_alerta_stock`).
- **Operaciones encapsuladas:** procedimientos `sp_*`, funciones `fn_*`, cursores `cur_*` y vistas `vw_*` consumidas en hora `America/Guayaquil`.

---

## 3. Flujo completo de una petición HTTP

1. El cliente envía una petición HTTP (GET o POST con token CSRF).
2. `SecurityMiddleware`, `SessionMiddleware`, `CommonMiddleware`, `CsrfViewMiddleware`, `MessageMiddleware` y `UsuarioSesionMiddleware` procesan la entrada.
3. `UsuarioSesionMiddleware` carga `request.usuario` y `request.menu_navegacion` desde PostgreSQL verificando que el usuario siga activo, e inyecta cabeceras `Cache-Control: no-store` en rutas protegidas.
4. `restaurante_web/urls.py` enruta hacia la app correspondiente; el decorador `@roles_permitidos` comprueba el rol.
5. La vista valida los datos con `forms.Form` y ejecuta operaciones vía `nucleo/db.py` (dentro de `transaction.atomic()`) o consultas sobre modelos `managed = False`.
6. Si PostgreSQL lanza un `RAISE EXCEPTION` o una violación FK (`IntegrityError`), `extraer_mensaje_bd` extrae el `diag.message_primary` de `psycopg 3` sin exponer trazas técnicas crudas al usuario.
7. Django renderiza HTML escapado (o `JsonResponse` en `/cocina/json/`, `/cocina/<id>/avanzar/`, `/reservas/disponibilidad/`) con las variables `:root` de `config` actualizadas.

### Diagrama 2: Flujo de una petición autenticada y protegida

```mermaid
sequenceDiagram
    actor U as Usuario (Navegador)
    participant MW as Middleware (Session / CSRF / UsuarioSesionMiddleware)
    participant Dec as Decorador @roles_permitidos
    participant V as Vista Django + Form
    participant DB as nucleo/db.py (psycopg 3)
    participant PG as PostgreSQL 16 (SP / Triggers)

    U->>MW: POST /pedidos/nuevo/ (con csrfmiddlewaretoken)
    MW->>MW: Valida cookie de sesion y token CSRF
    MW->>PG: Verifica usuario activo y carga menu por rol
    MW->>Dec: Pasa request.usuario
    Dec->>Dec: Comprueba si rol esta permitido (si no -> 403)
    Dec->>V: Ejecuta vista
    V->>V: Valida datos del formulario
    V->>DB: llamar_procedimiento("sp_abrir_pedido", params)
    DB->>PG: BEGIN / CALL sp_abrir_pedido(...)
    PG-->>DB: Ejecuta triggers (historial, total, mesa ocupada)
    alt Excepcion de negocio en PostgreSQL
        PG-->>DB: RAISE EXCEPTION (SQLSTATE)
        DB-->>V: Rollback + extraer_mensaje_bd()
        V-->>U: Redireccion con mensaje de error amable
    else Operacion exitosa
        PG-->>DB: COMMIT y retorno de pedido_id
        DB-->>V: pedido_id
        V-->>U: Redirect 302 a /pedidos/<pedido_id>/
    end
```

---

## 4. Comunicación entre módulos y JavaScript puro

- **Configuración global → Módulos operativos:**
  - `iva_porcentaje` (tabla `configuracion`) es leído por `facturacion/views.py` y enviado a `fn_desglose_pedido`.
  - `minutos_alerta_pedido` es leído por `pedidos/views.py` (`_construir_datos_cocina`) para `cur_pedidos_demorados` y por `reportes/views.py`.
  - `dias_proyeccion_stock` es leído por `inventario/views.py` y `reportes/views.py` para `cur_proyeccion_stock`.
  - Colores `color_primario`, `color_oscuro`, `color_acento` y `color_fondo` se inyectan como variables CSS en `templates/base.html`, afectando inmediatamente landing, login y todo el panel.
- **JavaScript puro (`static/js/app.js` y scripts acotados por plantilla):**
  - `static/js/app.js`: persistencia del sidebar colapsable en `localStorage`, drawer móvil en tableta, mostrar/ocultar contraseña y selector opcional de cuentas demo.
  - `pedidos/cocina.html`: `fetch` cada 3 s a `/cocina/json/` y envío `POST` AJAX a `/cocina/<id>/avanzar/` con `X-CSRFToken` y distinción explícita de respuestas `401`, `403` (CSRF/permisos), `404`, `400` (stock/transición) y `500`.
  - `pedidos/nuevo.html`: cálculo visual preliminar en cliente y filtros por categoría (el total definitivo siempre lo calcula PostgreSQL).
  - `reservas/index.html`: consulta `GET /reservas/disponibilidad/` hacia `fn_mesa_disponible`.
  - `reportes/index.html`: deserialización segura vía `json_script` (`#datos-graficos-reportes`) hacia Chart.js 4.4.3.

### Diagrama 3: Interacción de módulos Django con los objetos de PostgreSQL

```mermaid
flowchart LR
    subgraph DjangoApps["Aplicaciones Django"]
        N["nucleo (Auth / Panel / Salud)"]
        C["clientes"]
        M["mesas"]
        MN["menu"]
        P["pedidos y cocina"]
        F["facturacion"]
        U["usuarios y administracion"]
        I["inventario"]
        R["reservas"]
        RP["reportes"]
    end

    subgraph PostgreSQL["PostgreSQL 16 (Base restaurante)"]
        SP["Procedimientos (sp_*)"]
        FN["Funciones y Cursores (fn_* / cur_*)"]
        VW["Vistas (vw_*)"]
        TRG["Disparadores (trg_*)"]
        TBL["Tablas (managed=False)"]
    end

    C -->|"sp_registrar_cliente / fn_clasificar_cliente"| SP
    C --> FN
    M -->|"vw_estado_mesas / fn_mesa_disponible"| VW
    M --> FN
    P -->|"sp_abrir_pedido / agregar / avanzar / cancelar"| SP
    P -->|"vw_pedidos_cocina / cur_pedidos_demorados"| VW
    P -->|"Disparan historial, total, mesa y stock"| TRG
    F -->|"sp_generar_factura / cur_pedidos_sin_factura / fn_desglose_pedido"| SP
    F -->|"vw_facturacion_detallada"| VW
    I -->|"sp_reponer_ingrediente / sp_cierre_diario"| SP
    I -->|"vw_stock_critico / cur_ingredientes_criticos / cur_proyeccion_stock"| FN
    R -->|"sp_crear_reserva / sp_registrar_asistencia"| SP
    R -->|"fn_mesa_disponible / cur_cerrar_reservas_vencidas"| FN
    RP -->|"fn_ventas_por_fecha / fn_platos_mas_vendidos / cur_promedio_ventas_dia_semana"| FN
    RP -->|"vw_ventas_* / vw_ranking_platos / vw_reservas_cliente"| VW
    N --> TBL
    MN --> TBL
    U --> TBL
    TRG --> TBL
```

---

## 5. Infraestructura Docker y configuración de entorno

- Definida en [docker-compose.yml](../../docker-compose.yml): servicio `db` con imagen `postgres:16-alpine`, contenedor `restaurante_db`, zona horaria `America/Guayaquil`, persistencia en volumen nombrado `restaurante_pgdata` y scripts iniciales montados en solo lectura desde `./database` hacia `/docker-entrypoint-initdb.d`.
- El puerto externo por defecto es `5434` (`${DB_PORT:-5434}:5432`) para convivir sin conflictos con otras instancias locales en el puerto `5432`.
- La aplicación Django lee exclusivamente variables desde `django_app/.env` mediante `python-dotenv` en `restaurante_web/settings.py`, permitiendo alternar entre el contenedor local y una instancia remota PostgreSQL (como Supabase Session Pooler con `DB_SSLMODE=require`) sin modificar código fuente.
- `INSTALLED_APPS` excluye `django.contrib.auth`, `django.contrib.admin` y `django.contrib.contenttypes`; `migrate` crea únicamente las tablas internas `django_session` y `django_migrations`.
