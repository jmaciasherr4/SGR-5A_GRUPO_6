# Comparación con el Repositorio Original (`restaurante` vs `SGR_publicar`)

Comparación técnica realizada antes de la implementación de mejoras sobre `SGR_publicar`, evaluando exclusivamente `django_app/`, `database/`, `docs/`, `README.md`, `docker-compose.yml`, `.env.example`, `.gitignore` y `.gitattributes` (excluyendo `.venv`, `.env`, `__pycache__`, `media`, `logs`, `backups`, `referencias`, código PHP antiguo y `Dockerfile.web`).

---

## 1. Archivos existentes en `restaurante` que no están en `SGR_publicar`

| Archivo en original | Motivo de exclusión / Estado |
|---|---|
| `database/cambios/.gitkeep` | No se perdió por error: `database/cambios/` ya contiene `01_configuracion_sistema.sql` y `02_mejoras_docente.sql`, por lo que Git conserva el directorio sin archivo marcador vacío. |

*(En `django_app/` no faltó ningún archivo fuente al comparar contra el original).*

---

## 2. Archivos nuevos o propios en `SGR_publicar`

| Archivo / Carpeta en `SGR_publicar` | Motivo |
|---|---|
| `docs/diseno_figma/*.png` (22 capturas) | Copiadas desde `referencias/figma_capturas/` (< 10 MB) para conservar la referencia visual sin subir el prototipo React/Next.js. |
| `database/verificacion/verificacion.sql` | Copia organizada de `tests/verificacion.sql` fuera del primer nivel de `database/` para que Docker no la ejecute automáticamente en arranques limpios. |

---

## 3. Archivos presentes en ambas versiones con diferencias relevantes

| Archivo | Diferencia detectada en la línea base |
|---|---|
| `README.md` (raíz) | Original documenta la versión PHP 8.2; `SGR_publicar` documenta la versión oficial en Django + Docker PostgreSQL 16. |
| `docker-compose.yml` | Original conserva el servicio `web` de PHP; `SGR_publicar` lo retira y mantiene únicamente `db` (`postgres:16-alpine`, puerto `5434`, volumen `restaurante_pgdata`, `healthcheck`). |
| `.env.example` (raíz) | Original mezcla variables PHP (`APP_*`); `SGR_publicar` conserva únicamente `DB_*` usadas por Docker. |
| `.gitignore` (raíz) | `SGR_publicar` amplía exclusiones para Python/Django (`.venv/`, `**/.env`, `__pycache__/`, `django_app/media/`, `logs/`, `backups/`, `referencias/`). |
| `docs/decisiones.md`, `docs/dificultades.md`, `docs/estado_requisitos.md`, `docs/predicciones.md`, `docs/pruebas.md` | Adaptados en `SGR_publicar` para contextualizar la etapa inicial PHP, enlazar a `django_app/` y retirar contraseñas literales o rutas a evidencias inexistentes. |
| `django_app/docs/arquitectura.md` | En `SGR_publicar` se convirtieron dos enlaces absolutos locales (`file:///...`) a rutas relativas del repositorio. |
| `database/cambios/02_mejoras_docente.sql` y `database/99_cargar_programables.sh` | Idénticos byte a byte entre ambas carpetas. |

---

## 4. Estado comparativo de funcionalidades clave (previo a las mejoras finales)

| Funcionalidad | Versión original (`restaurante/django_app`) | Línea base `SGR_publicar/django_app` | Observación técnica |
|---|---|---|---|
| **CRUD de ingredientes del inventario** | Parcial: `inventario/` tenía listado, detalle, reposición (`sp_reponer_ingrediente`), alertas y cierre; `administracion/catalogos/` tenía crear y eliminar ingredientes (`ingrediente_crear`, `ingrediente_eliminar`), pero **no existía edición completa** ni creación/edición/eliminación directa desde `inventario/`. | Idéntico al original antes de las mejoras. | Se reutiliza y completa directamente en `inventario/` sin duplicar ni romper `administracion/`. |
| **Administración de zonas de mesas** | Parcial: `mesa.zona` se gestionaba como texto libre con `<datalist>` fijo (`Salón Principal`, `Terraza`, `Salón Privado`), **sin listado ni renombrado transaccional de zonas**. | Idéntico al original antes de las mejoras. | Se agrega gestión y renombrado de zonas en `mesas/` conservando `mesa.zona` como `VARCHAR(50)`. |
| **CRUD de categorías del menú** | Completo: `menu/views.py` ya implementaba crear (`categorias`), editar/renombrar (`editar_categoria`) y eliminar con captura `ON DELETE RESTRICT` (`eliminar_categoria`). | Idéntico al original (completo). | Se conserva íntegramente. |
| **Predicciones P1, P4, P6** | Solo existieron en PHP (`src/models/PrediccionModel.php`), no en Django (`reportes/` cubría métricas históricas con vistas y funciones SQL). | Idéntico al original antes de las mejoras. | Documentado en `docs/predicciones.md` y evaluado para vista `/reportes/predicciones/`. |
