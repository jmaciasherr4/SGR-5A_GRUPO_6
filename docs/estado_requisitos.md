# Matriz de Estado de Requisitos del Sistema (Versión Django)

Materia: **Administración de Bases de Datos (UTEQ)**  
Proyecto: **Sistema Web de Gestión de Restaurante**  
Aplicación vigente: `django_app/` sobre **PostgreSQL 16**

---

## 1. Requisitos funcionales principales e integración con PostgreSQL

| Código | Requisito / Descripción | Prioridad | Estado actual (Django) | Módulos / Archivos en `django_app/` | Prueba asociada |
|---|---|---|---|---|---|
| **RF-01** | Iniciar y cerrar sesión según credenciales (`bcrypt`) y rol | Alta | **Completado** | `nucleo/auth.py`, `nucleo/views.py`, `nucleo/middleware.py` | `tests/test_fase0.py`, `tests/test_fase1.py` |
| **RF-02** | Gestión de usuarios (CRUD), restablecimiento de clave y baja lógica | Alta | **Completado** | `usuarios/views.py`, `usuarios/forms.py`, `usuarios/urls.py` | `tests/test_fase4.py` |
| **RF-03** | Control de acceso por rol (HTTP 403 recuperable, CSRF y menú adaptativo) | Alta | **Completado** | `nucleo/decoradores.py`, `nucleo/middleware.py`, `templates/nucleo/403.html` | `tests/test_fase1.py` .. `tests/test_fase5.py` |
| **RF-04** | Gestión de clientes (`sp_registrar_cliente`, `fn_clasificar_cliente`, cédula única) | Alta | **Completado** | `clientes/views.py`, `clientes/forms.py`, `clientes/urls.py` | `tests/test_fase2.py` |
| **RF-05 / RF-06** | Gestión de reservas (`fn_mesa_disponible`, `sp_crear_reserva`, `sp_registrar_asistencia`) | Alta | **Completado** | `reservas/views.py`, `reservas/forms.py`, `reservas/urls.py` | `tests/test_fase5.py` |
| **RF-07** | Gestión de mesas (`vw_estado_mesas`, prioridad de pedidos/reservas y estados) | Alta | **Completado** | `mesas/views.py`, `mesas/forms.py`, `mesas/urls.py` | `tests/test_fase2.py` |
| **RF-08** | Menú y categorías (precio > 0, baja lógica y bloqueo FK) | Alta | **Completado** | `menu/views.py`, `menu/forms.py`, `menu/urls.py` | `tests/test_fase2.py` |
| **RF-09** | Creación de pedido (`sp_abrir_pedido`, `sp_agregar_item_pedido`, totales y mesa en BD) | Alta | **Completado** | `pedidos/views.py`, `pedidos/urls.py`, `templates/pedidos/nuevo.html` | `tests/test_fase3.py` |
| **RF-10** | Flujo de estados en cocina (`sp_avanzar_estado_pedido`, `vw_pedidos_cocina`, `cur_pedidos_demorados`) | Alta | **Completado** | `pedidos/views.py`, `pedidos/cocina_urls.py`, `templates/pedidos/cocina.html` | `tests/test_fase3.py` |
| **RF-11** | Modificar/cancelar pedido solo en estado `pendiente` (`sp_cancelar_pedido`) | Media | **Completado** | `pedidos/views.py`, `templates/pedidos/detalle.html` | `tests/test_fase3.py` |
| **Facturación** | Cobro de pedidos entregados (`cur_pedidos_sin_factura`, `fn_desglose_pedido`, `sp_generar_factura`) | Alta | **Completado** | `facturacion/views.py`, `facturacion/urls.py`, `templates/facturacion/` | `tests/test_fase3.py` |
| **Inventario y Cierre** | Stock (`fn_nivel_stock`, `vw_stock_critico`), reposición (`sp_reponer_ingrediente`) y cierre (`sp_cierre_diario`) | Alta | **Completado** | `inventario/views.py`, `inventario/forms.py`, `inventario/urls.py` | `tests/test_fase5.py` |
| **Administración** | Configuración dinámica (`configuracion`, `landing_modulo`), subida segura de imágenes y catálogos | Alta | **Completado** | `administracion/views.py`, `administracion/forms.py`, `nucleo/configuracion.py` | `tests/test_fase1.py`, `tests/test_fase4.py` |

---

## 2. Cobertura de Analítica y Proyecciones (P1, P4, P6 vs. Reportes en Django)

| Requisito | Qué cubre hoy Django (`django_app/reportes/`) | Qué cubrió la etapa inicial PHP |
|---|---|---|
| **P1 — Comportamiento horario** | Implementado en `/reportes/predicciones/` (`reportes/views.py`): proyecta pedidos esperados por franja horaria (10:00 a 22:00) promediando las últimas 4 semanas del mismo día en zona Guayaquil, más análisis histórico en `vw_ventas_por_hora`. | Proyección puntual equivalente por fecha futura en `PrediccionModel.php` (historial de Git). |
| **P4 — Platos más demandados** | Implementado en `/reportes/predicciones/`: top 10 platos activos esperados para la fecha objetivo, además de `fn_platos_mas_vendidos(desde, hasta, limite)`, `vw_ranking_platos` y `cur_platos_baja_rotacion`. | Proyección puntual equivalente en `PrediccionModel.php` (historial de Git). |
| **P6 — Ventas esperadas y promedios por día** | Implementado en `/reportes/predicciones/` (promedio, máximo, mínimo y últimos 7 días), complementado con `cur_promedio_ventas_dia_semana()`, `fn_ventas_por_fecha()`, `vw_ventas_diarias` y `cur_proyeccion_stock(dias)`. | Estimación puntual USD (`AVG`, `MAX`, `MIN`) y sparkline de 7 días en `PrediccionModel.php`. |
