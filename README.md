# Sistema de Gestión de Restaurante (SGR)

Aplicación web para la gestión integral de restaurantes pequeños y medianos, desarrollada con **Django** y **PostgreSQL 16** en Docker. Centraliza reservas, mapa de mesas, menú y categorías, toma de pedidos, tablero de cocina en tiempo real, inventario y cierre diario, facturación, reportes analíticos con gráficos y configuración dinámica del sitio por parte del administrador.

---

## 1. Tecnologías utilizadas

| Capa | Tecnología | Versión en el proyecto |
|---|---|---|
| Lenguaje | Python | `3.14.10` |
| Framework web | Django | `6.1.4` |
| Base de datos | PostgreSQL (Docker `postgres:16-alpine`) | `16` |
| Controlador PostgreSQL | `psycopg[binary]` | `3.3.10` |
| Cifrado y utilidades | `bcrypt`, `python-dotenv`, `Pillow` | `5.1.0`, `1.2.4`, `13.0.0` |
| Interfaz e íconos | Bootstrap + Bootstrap Icons (CDN) | `5.3.3` / `1.11.3` |
| Gráficos estadísticos | Chart.js (CDN) | `4.4.3` |

---

## 2. Requisitos previos

1. **Docker Desktop** instalado y en ejecución.
2. **Python 3.14** (probado en `3.14.10`) con `pip` y `venv`.
3. **Git** para clonar el repositorio.

---

## 3. Instalación y ejecución desde cero (PowerShell)

Ejecuta **un comando por paso** en PowerShell:

1. Clonar el repositorio e ingresar a la carpeta del proyecto:

2. Crear el archivo `.env` en la raíz a partir de la plantilla y definir tu clave local en `DB_PASSWORD`:
```powershell
Copy-Item .env.example .env
```
*(Abre `.env` y reemplaza `cambia_esta_clave` por la contraseña que usarás en tu PostgreSQL local).*

3. Levantar el contenedor de PostgreSQL 16 en Docker:
```powershell
docker compose up -d
```

4. Comprobar que el contenedor `restaurante_db` está saludable (`healthy`) en el puerto `5434` (el primer arranque tarda aproximadamente **15 a 30 segundos** mientras inicializa tablas, datos históricos y los 50 elementos programables):
```powershell
docker compose ps
```

5. Ingresar a la carpeta de la aplicación Django:
```powershell
cd django_app
```

6. Crear el entorno virtual de Python:
```powershell
python -m venv .venv
```

7. Activar el entorno virtual:
```powershell
.\.venv\Scripts\Activate.ps1
```

8. Instalar las dependencias del proyecto:
```powershell
pip install -r requirements.txt
```

9. Copiar la plantilla `.env.example` de Django a `.env`:
```powershell
Copy-Item .env.example .env
```

10. Generar una `DJANGO_SECRET_KEY` nueva para tu archivo `django_app/.env`:
```powershell
.\.venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```
*(Abre `django_app/.env`, pega la clave generada en `DJANGO_SECRET_KEY` y verifica que `DB_HOST=127.0.0.1`, `DB_PORT=5434`, `DB_DATABASE=restaurante`, `DB_USERNAME=restaurante_user` y `DB_PASSWORD` coincidan exactamente con los valores del `.env` de la raíz).*

11. Crear las tablas internas de sesiones y migraciones de Django (**solo crea `django_session` y `django_migrations`**; las 20 tablas del negocio usan `managed = False` y no se alteran):
```powershell
.\.venv\Scripts\python.exe manage.py migrate
```

12. Comprobar que la configuración de Django no tiene errores:
```powershell
.\.venv\Scripts\python.exe manage.py check
```

13. Iniciar el servidor de desarrollo:
```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

14. Abrir en el navegador:
- Portada e ingreso al sistema: `http://127.0.0.1:8000/`
- Verificación técnica de PostgreSQL y los 50 elementos programables (con `DJANGO_DEBUG=True`): `http://127.0.0.1:8000/salud/`

---

## 4. Usuarios de prueba

Los usuarios iniciales están sembrados en `database/02_datos_base.sql` con hashes `bcrypt` compatibles con la autenticación propia del sistema. La contraseña inicial de demostración está definida directamente en ese script semilla y es **únicamente para desarrollo**:

| Usuario | Rol | Descripción breve |
|---|---|---|
| `admin` | `administrador` | Acceso total a todos los módulos, configuración dinámica y reportes |
| `mesero1` | `mesero` | Clientes, mesas (consulta/estado), menú (consulta), pedidos, entregas y reservas |
| `cajero1` | `cajero` | Módulo de facturación, desglose tributario y emisión de comprobantes |
| `cocinero1` | `cocinero` | Tablero Kanban de cocina en tiempo real y consulta del menú |

---

## 5. Módulos y permisos por rol

| Módulo | Ruta principal | Roles autorizados |
|---|---|---|
| Portada dinámica, Login y Panel | `/`, `/login/`, `/panel/` | Todos los roles autenticados |
| Verificación de BD y programables | `/salud/` | Público solo en desarrollo (`DJANGO_DEBUG=True`) |
| Clientes | `/clientes/` | `administrador`, `mesero` |
| Mesas | `/mesas/` | `administrador` (CRUD), `mesero` (consulta y estado) |
| Menú y Categorías | `/menu/`, `/menu/categorias/` | `administrador` (CRUD), `mesero` y `cocinero` (solo consulta) |
| Pedidos | `/pedidos/` | `administrador`, `mesero` |
| Cocina (Kanban en tiempo real) | `/cocina/` | `administrador`, `cocinero` (`pendiente -> en_preparacion -> listo`), `mesero` (`listo -> entregado`) |
| Facturación | `/facturacion/` | `administrador`, `cajero` |
| Reservas | `/reservas/` | `administrador`, `mesero` |
| Inventario y Cierre diario | `/inventario/` | `administrador` |
| Reportes y Gráficos (Chart.js) | `/reportes/` | `administrador` |
| Usuarios | `/usuarios/` | `administrador` |
| Configuración dinámica y Catálogos | `/administracion/configuracion/`, `/administracion/catalogos/` | `administrador` |

---

## 6. Base de datos y elementos programables

Toda la lógica crítica de integridad y negocio reside en **PostgreSQL 16**; Django actúa como capa de presentación, autenticación, autorización, validación de formularios y orquestación parametrizada mediante [`django_app/nucleo/db.py`](django_app/nucleo/db.py).

| Tipo de objeto | Cantidad | Prefijo | Ubicación |
|---|---|---|---|
| Funciones escalares y de tabla | 10 | `fn_*` | [`database/programables/01_funciones.sql`](database/programables/01_funciones.sql) |
| Disparadores | 10 | `trg_*` | [`database/programables/02_disparadores.sql`](database/programables/02_disparadores.sql) y [`07_correcciones.sql`](database/programables/07_correcciones.sql) |
| Funciones tipo cursor/tabla | 10 | `cur_*` | [`database/programables/03_cursores.sql`](database/programables/03_cursores.sql) |
| Vistas SQL | 10 | `vw_*` | [`database/programables/04_vistas.sql`](database/programables/04_vistas.sql) |
| Procedimientos almacenados | 10 | `sp_*` | [`database/programables/05_procedimientos.sql`](database/programables/05_procedimientos.sql) |

**Orden de carga automática (volumen vacío):** al iniciar Docker por primera vez, PostgreSQL ejecuta `01_schema.sql`, `02_datos_base.sql`, `03_datos_historicos.sql` y luego [`database/99_cargar_programables.sh`](database/99_cargar_programables.sh), que carga `cambios/01_configuracion_sistema.sql`, `programables/00_preparacion.sql`, `01` a `05`, `07_correcciones.sql` y, al final después de los programables, [`database/cambios/02_mejoras_docente.sql`](database/cambios/02_mejoras_docente.sql) (correo del cliente, pagos mixtos y parámetros adicionales). Los archivos [`database/programables/06_pruebas.sql`](database/programables/06_pruebas.sql) y [`database/verificacion/verificacion.sql`](database/verificacion/verificacion.sql) son de **ejecución manual** para pruebas en `psql` o DBeaver.

---

## 7. Reiniciar la base de datos desde cero

> [!CAUTION]
> El modificador `-v` **elimina el volumen `restaurante_pgdata` y borra todos los datos** almacenados localmente (pedidos nuevos, usuarios creados, cambios de configuración, etc.). Úsalo únicamente cuando necesites reconstruir la base desde cero.

Desde la raíz del repositorio:

1. Detener el contenedor y eliminar el volumen:
```powershell
docker compose down -v
```

2. Volver a crear e inicializar PostgreSQL:
```powershell
docker compose up -d
```

---

## 8. Usar Supabase en lugar de Docker local

Si deseas conectar la aplicación a un proyecto **Supabase** en la nube en lugar del contenedor Docker local:

1. Carga en tu proyecto Supabase los scripts de `database/` en el orden indicado en la sección anterior.
2. En `django_app/.env`, comenta el bloque de conexión local (`127.0.0.1:5434`) y completa los datos del **Session Pooler** siguiendo la guía comentada en [`django_app/.env.example`](django_app/.env.example) (`DB_PORT=5432`, `DB_DATABASE=postgres`, `DB_SSLMODE=require` y las credenciales de tu proyecto).
3. Ejecuta `.\.venv\Scripts\python.exe manage.py migrate` desde `django_app/` para crear `django_session` y `django_migrations`.

---

## 8.1 Configuración opcional de correo electrónico (comprobantes)

Por defecto, `django_app/.env.example` configura `EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend`, imprimiendo los comprobantes en la consola del servidor sin requerir credenciales SMTP. Si deseas enviar correos reales (por ejemplo con Gmail mediante contraseña de aplicación), ajusta estas variables en `django_app/.env` (nunca subas ese archivo a Git):

```text
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_HOST_USER=tu_correo@gmail.com
EMAIL_HOST_PASSWORD=tu_contrasena_de_aplicacion
EMAIL_USE_TLS=True
DEFAULT_FROM_EMAIL=tu_correo@gmail.com
```

---

## 9. Ejecución de pruebas automatizadas

Las pruebas viven en `django_app/tests/` y ejecutan operaciones reales contra PostgreSQL dentro de transacciones con rollback automático. Desde `django_app/`:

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

---

## 10. Estructura de carpetas

```text
/
├─ .gitattributes
├─ .gitignore
├─ .env.example
├─ docker-compose.yml
├─ README.md
├─ database/
│  ├─ 01_schema.sql
│  ├─ 02_datos_base.sql
│  ├─ 03_datos_historicos.sql
│  ├─ 99_cargar_programables.sh
│  ├─ cambios/
│  │  └─ 01_configuracion_sistema.sql
│  ├─ programables/
│  │  ├─ 00_preparacion.sql
│  │  ├─ 01_funciones.sql
│  │  ├─ 02_disparadores.sql
│  │  ├─ 03_cursores.sql
│  │  ├─ 04_vistas.sql
│  │  ├─ 05_procedimientos.sql
│  │  ├─ 06_pruebas.sql
│  │  └─ 07_correcciones.sql
│  └─ verificacion/
│     └─ verificacion.sql
├─ django_app/
│  ├─ .env.example
│  ├─ .gitignore
│  ├─ manage.py
│  ├─ requirements.txt
│  ├─ README.md
│  ├─ docs/
│  │  ├─ arquitectura.md
│  │  └─ guion_demo.md
│  ├─ restaurante_web/
│  ├─ nucleo/ clientes/ mesas/ menu/ pedidos/ facturacion/ usuarios/ administracion/ inventario/ reservas/ reportes/
│  ├─ static/
│  ├─ templates/
│  └─ tests/
│     └─ test_fase0.py .. test_fase5.py
└─ docs/
   ├─ decisiones.md
   ├─ dificultades.md
   ├─ estado_requisitos.md
   ├─ predicciones.md
   ├─ pruebas.md
   └─ diseno_figma/
```

---

## 11. Documentación adicional

- **Documentación detallada de la aplicación Django:** [django_app/README.md](django_app/README.md)
- **Arquitectura técnica y diagramas Mermaid:** [django_app/docs/arquitectura.md](django_app/docs/arquitectura.md)
- **Guion de demostración en vivo:** [django_app/docs/guion_demo.md](django_app/docs/guion_demo.md)
- **Documentación académica y registro histórico:**
  - [docs/decisiones.md](docs/decisiones.md)
  - [docs/dificultades.md](docs/dificultades.md)
  - [docs/estado_requisitos.md](docs/estado_requisitos.md)
  - [docs/pruebas.md](docs/pruebas.md)
  - [docs/predicciones.md](docs/predicciones.md)

---

## 12. Historia del proyecto

La primera versión funcional de este sistema se desarrolló inicialmente en **PHP 8.2** sin frameworks sobre PostgreSQL 16 y posteriormente fue reconstruida por completo en **Django** para integrar los 50 elementos programables de la base de datos y las vistas unificadas de interfaz. Ese código PHP inicial permanece disponible en el **historial de Git** de este repositorio (commits anteriores) como respaldo histórico.

---

## 13. Autores y contexto académico

- **Autores:**
  - ALCIVAR VELEZ ANDERSON ADONIS
  - ARTEAGA ALAVA DANELA DAYANA
  - MACIAS HERRERA JOSTHYN ESTEBAN
  - RIZZO VELEZ EDSON NAGIB
- **Institución:** Universidad Técnica Estatal de Quevedo (UTEQ)
- **Facultad y carrera:** Facultad de Ciencias de la Computación — Ingeniería de Software
- **Curso y asignatura:** Quinto semestre, paralelo A — Administración de Base de Datos
- **Docente:** CORDERO BAZURTO JOSE STEVEN
