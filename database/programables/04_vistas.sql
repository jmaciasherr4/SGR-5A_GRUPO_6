-- ============================================================================
-- 04_vistas.sql — 10 vistas
-- Todas las fechas/horas se convierten a la zona America/Guayaquil porque
-- Supabase guarda y entrega los timestamptz en UTC.
-- ============================================================================

-- VISTA 01: pantalla de cocina — pedidos activos con sus ítems y tiempo de espera
CREATE OR REPLACE VIEW vw_pedidos_cocina AS
SELECT pe.id AS pedido_id,
       pe.estado,
       pe.tipo,
       m.numero AS mesa,
       STRING_AGG(pl.nombre || ' x' || d.cantidad, ', ' ORDER BY pl.nombre) AS items,
       ROUND(EXTRACT(EPOCH FROM (now() - pe.creado_en)) / 60) AS minutos_espera
FROM pedido pe
JOIN detalle_pedido d ON d.pedido_id = pe.id
JOIN plato pl         ON pl.id = d.plato_id
LEFT JOIN mesa m      ON m.id = pe.mesa_id
WHERE pe.estado IN ('pendiente', 'en_preparacion')
GROUP BY pe.id, pe.estado, pe.tipo, m.numero, pe.creado_en
ORDER BY pe.creado_en;

-- VISTA 02: reporte administrativo — ventas por día
CREATE OR REPLACE VIEW vw_ventas_diarias AS
SELECT (f.emitida_en AT TIME ZONE 'America/Guayaquil')::DATE AS fecha,
       COUNT(*)                           AS facturas,
       SUM(f.total)                       AS total_ventas,
       ROUND(AVG(f.total), 2)             AS ticket_promedio
FROM factura f
GROUP BY (f.emitida_en AT TIME ZONE 'America/Guayaquil')::DATE
ORDER BY fecha DESC;

-- VISTA 03: ventas por forma de pago con su porcentaje
CREATE OR REPLACE VIEW vw_ventas_forma_pago AS
SELECT f.forma_pago,
       COUNT(*)     AS facturas,
       SUM(f.total) AS total_ventas,
       ROUND(100 * SUM(f.total) / SUM(SUM(f.total)) OVER (), 2) AS porcentaje
FROM factura f
GROUP BY f.forma_pago
ORDER BY total_ventas DESC;

-- VISTA 04: ranking de platos por unidades vendidas
CREATE OR REPLACE VIEW vw_ranking_platos AS
SELECT RANK() OVER (ORDER BY SUM(d.cantidad) DESC) AS posicion,
       p.nombre AS plato,
       c.nombre AS categoria,
       SUM(d.cantidad) AS unidades,
       SUM(d.cantidad * d.precio_unitario) AS ingresos
FROM detalle_pedido d
JOIN pedido pe        ON pe.id = d.pedido_id AND pe.estado <> 'cancelado'
JOIN plato p          ON p.id = d.plato_id
JOIN categoria_menu c ON c.id = p.categoria_id
GROUP BY p.id, p.nombre, c.nombre
ORDER BY posicion, plato;

-- VISTA 05: mapa de mesas — estado, pedido abierto y próxima reserva
CREATE OR REPLACE VIEW vw_estado_mesas AS
SELECT m.numero AS mesa,
       m.zona,
       m.capacidad,
       m.estado,
       (SELECT MIN(pe.id) FROM pedido pe
         WHERE pe.mesa_id = m.id AND pe.estado IN ('pendiente', 'en_preparacion', 'listo')) AS pedido_abierto,
       (SELECT MIN(r.fecha + r.hora_inicio) FROM reserva r
         WHERE r.mesa_id = m.id AND r.estado = 'activa'
           AND r.fecha >= (now() AT TIME ZONE 'America/Guayaquil')::DATE) AS proxima_reserva
FROM mesa m
ORDER BY m.numero;

-- VISTA 06: facturación detallada (cajero, mesero, mesa)
CREATE OR REPLACE VIEW vw_facturacion_detallada AS
SELECT f.id AS factura,
       f.emitida_en AT TIME ZONE 'America/Guayaquil' AS emitida_local,
       pe.id AS pedido,
       pe.tipo,
       m.numero AS mesa,
       pc.nombres || ' ' || pc.apellidos AS cajero,
       pm.nombres || ' ' || pm.apellidos AS mesero,
       f.forma_pago,
       f.total
FROM factura f
JOIN pedido pe   ON pe.id = f.pedido_id
LEFT JOIN mesa m ON m.id = pe.mesa_id
JOIN usuario uc  ON uc.id = f.usuario_id
JOIN persona pc  ON pc.id = uc.persona_id
JOIN usuario um  ON um.id = pe.usuario_id
JOIN persona pm  ON pm.id = um.persona_id;

-- VISTA 07: inventario en riesgo (usa fn_nivel_stock)
CREATE OR REPLACE VIEW vw_stock_critico AS
SELECT i.id AS ingrediente_id,
       i.nombre AS ingrediente,
       i.unidad,
       i.stock_actual,
       i.stock_minimo,
       fn_nivel_stock(i.id) AS nivel
FROM ingrediente i
WHERE fn_nivel_stock(i.id) <> 'normal'
ORDER BY i.stock_actual / NULLIF(i.stock_minimo, 0);

-- VISTA 08: ventas por categoría del menú
CREATE OR REPLACE VIEW vw_ventas_por_categoria AS
SELECT c.nombre AS categoria,
       SUM(d.cantidad) AS unidades,
       SUM(d.cantidad * d.precio_unitario) AS ingresos,
       ROUND(100 * SUM(d.cantidad * d.precio_unitario)
             / SUM(SUM(d.cantidad * d.precio_unitario)) OVER (), 2) AS porcentaje
FROM detalle_pedido d
JOIN pedido pe        ON pe.id = d.pedido_id AND pe.estado <> 'cancelado'
JOIN plato p          ON p.id = d.plato_id
JOIN categoria_menu c ON c.id = p.categoria_id
GROUP BY c.nombre
ORDER BY ingresos DESC;

-- VISTA 09: demanda por hora del día (franjas pico)
CREATE OR REPLACE VIEW vw_ventas_por_hora AS
SELECT EXTRACT(HOUR FROM pe.creado_en AT TIME ZONE 'America/Guayaquil')::INT AS hora,
       COUNT(*)      AS pedidos,
       SUM(pe.total) AS ventas
FROM pedido pe
WHERE pe.estado <> 'cancelado'
GROUP BY 1
ORDER BY hora;

-- VISTA 10: comportamiento de reservas por cliente
CREATE OR REPLACE VIEW vw_reservas_cliente AS
SELECT cl.id AS cliente_id,
       pe.nombres || ' ' || pe.apellidos AS cliente,
       COUNT(r.id)                                      AS total_reservas,
       COUNT(r.id) FILTER (WHERE r.estado = 'cumplida') AS cumplidas,
       COUNT(r.id) FILTER (WHERE r.estado = 'cancelada') AS canceladas,
       COUNT(r.id) FILTER (WHERE r.estado = 'activa')   AS activas,
       ROUND(100.0 * COUNT(r.id) FILTER (WHERE r.asistio)
             / NULLIF(COUNT(r.id) FILTER (WHERE r.asistio IS NOT NULL), 0), 1) AS porcentaje_asistencia
FROM cliente cl
JOIN persona pe       ON pe.id = cl.persona_id
LEFT JOIN reserva r   ON r.cliente_id = cl.id
GROUP BY cl.id, pe.nombres, pe.apellidos
ORDER BY total_reservas DESC, cliente;
