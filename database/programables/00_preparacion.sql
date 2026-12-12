-- ============================================================================
-- 00_preparacion.sql
-- Tablas auxiliares y datos de prueba adicionales para los elementos programables
-- EJECUTAR DESPUÉS de 01_schema.sql, 02_datos_base.sql y 03_datos_historicos.sql
-- y ANTES de 01_funciones.sql ... 05_procedimientos.sql
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 1. TABLAS AUXILIARES
-- ---------------------------------------------------------------------------
-- Alertas generadas automáticamente cuando un ingrediente llega al mínimo
CREATE TABLE IF NOT EXISTS alerta_stock (
    id SERIAL PRIMARY KEY,
    ingrediente_id INT NOT NULL REFERENCES ingrediente(id) ON DELETE RESTRICT,
    stock_actual NUMERIC(10,2) NOT NULL,
    stock_minimo NUMERIC(10,2) NOT NULL,
    generada_en TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atendida BOOLEAN NOT NULL DEFAULT FALSE
);

-- Resumen de cierre de caja diario
CREATE TABLE IF NOT EXISTS cierre_diario (
    fecha DATE PRIMARY KEY,
    total_pedidos INT NOT NULL DEFAULT 0,
    total_ventas NUMERIC(12,2) NOT NULL DEFAULT 0,
    ticket_promedio NUMERIC(10,2) NOT NULL DEFAULT 0,
    ventas_efectivo NUMERIC(12,2) NOT NULL DEFAULT 0,
    ventas_tarjeta NUMERIC(12,2) NOT NULL DEFAULT 0,
    ventas_transferencia NUMERIC(12,2) NOT NULL DEFAULT 0,
    generado_en TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_alerta_stock_ingrediente ON alerta_stock(ingrediente_id);

-- ---------------------------------------------------------------------------
-- 2. DATOS DE PRUEBA ADICIONALES
--    (los datos históricos solo tienen pedidos 'entregado' y facturados; no hay
--     reservas, ni pedidos activos, ni movimientos de inventario)
-- ---------------------------------------------------------------------------

-- 2.1 Movimientos de inventario iniciales (entradas)
INSERT INTO movimiento_inventario (ingrediente_id, tipo, cantidad, fecha, usuario_id)
SELECT id, 'entrada', stock_actual, CURRENT_TIMESTAMP - INTERVAL '30 days', 1
FROM ingrediente
WHERE NOT EXISTS (SELECT 1 FROM movimiento_inventario);

-- 2.2 Dos ingredientes cerca del mínimo para probar alertas
UPDATE ingrediente SET stock_actual = 5.50 WHERE id = 3;   -- Carne de res (mín. 5)
UPDATE ingrediente SET stock_actual = 31.00 WHERE id = 6;  -- Plátano verde (mín. 30)

-- 2.3 Reservas de prueba (fechas relativas a hoy)
INSERT INTO reserva (cliente_id, mesa_id, fecha, hora_inicio, num_personas, estado, asistio) VALUES
    -- Cliente 1: cliente frecuente (4 reservas cumplidas)
    (1, 2, CURRENT_DATE - 30, '13:00', 3, 'cumplida', TRUE),
    (1, 2, CURRENT_DATE - 21, '13:00', 4, 'cumplida', TRUE),
    (1, 3, CURRENT_DATE - 14, '20:00', 2, 'cumplida', TRUE),
    (1, 3, CURRENT_DATE - 7,  '20:00', 4, 'cumplida', TRUE),
    -- Cliente 2: regular (2 cumplidas + 1 cancelada)
    (2, 4, CURRENT_DATE - 20, '19:30', 5, 'cumplida', TRUE),
    (2, 4, CURRENT_DATE - 10, '19:30', 6, 'cumplida', TRUE),
    (2, 5, CURRENT_DATE - 5,  '12:30', 2, 'cancelada', NULL),
    -- Cliente 3: una reserva cumplida
    (3, 6, CURRENT_DATE - 12, '14:00', 4, 'cumplida', TRUE),
    -- Reservas ACTIVAS ya vencidas (nadie las cerró): las procesa el cursor de no-show
    (4, 7, CURRENT_DATE - 3, '13:00', 2, 'activa', NULL),
    (5, 8, CURRENT_DATE - 2, '20:00', 4, 'activa', NULL),
    -- Reservas futuras activas
    (6, 9, CURRENT_DATE + 2, '20:00', 6, 'activa', NULL),
    (7, 11, CURRENT_DATE + 3, '13:00', 8, 'activa', NULL);

-- 2.4 Pedidos activos (para cocina, demoras y ocupación de mesas)
DO $$
DECLARE v_id INT;
BEGIN
    -- Pedido pendiente hace 35 minutos (mesa 2)
    INSERT INTO pedido (mesa_id, usuario_id, tipo, estado, num_comensales, total, creado_en)
    VALUES (2, 2, 'mesa', 'pendiente', 3, 0, now() - INTERVAL '35 minutes') RETURNING id INTO v_id;
    INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad, precio_unitario) VALUES
        (v_id, 5, 2, 4.50), (v_id, 10, 3, 1.50);
    UPDATE pedido SET total = 13.50 WHERE id = v_id;

    -- Pedido en preparación hace 12 minutos (mesa 3)
    INSERT INTO pedido (mesa_id, usuario_id, tipo, estado, num_comensales, total, creado_en)
    VALUES (3, 2, 'mesa', 'en_preparacion', 2, 0, now() - INTERVAL '12 minutes') RETURNING id INTO v_id;
    INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad, precio_unitario) VALUES
        (v_id, 7, 1, 7.50), (v_id, 2, 1, 6.50);
    UPDATE pedido SET total = 14.00 WHERE id = v_id;

    -- Pedido para llevar pendiente hace 3 minutos
    INSERT INTO pedido (mesa_id, usuario_id, tipo, estado, num_comensales, total, creado_en)
    VALUES (NULL, 2, 'llevar', 'pendiente', 1, 0, now() - INTERVAL '3 minutes') RETURNING id INTO v_id;
    INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad, precio_unitario) VALUES
        (v_id, 8, 1, 4.00), (v_id, 11, 1, 2.00);
    UPDATE pedido SET total = 6.00 WHERE id = v_id;

    -- Dos pedidos entregados ayer que todavía NO tienen factura
    INSERT INTO pedido (mesa_id, usuario_id, tipo, estado, num_comensales, total, creado_en)
    VALUES (6, 2, 'mesa', 'entregado', 2, 0, now() - INTERVAL '1 day') RETURNING id INTO v_id;
    INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad, precio_unitario) VALUES
        (v_id, 9, 2, 8.00), (v_id, 12, 2, 2.50);
    UPDATE pedido SET total = 21.00 WHERE id = v_id;

    INSERT INTO pedido (mesa_id, usuario_id, tipo, estado, num_comensales, total, creado_en)
    VALUES (NULL, 2, 'llevar', 'entregado', 1, 0, now() - INTERVAL '1 day 2 hours') RETURNING id INTO v_id;
    INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad, precio_unitario) VALUES
        (v_id, 6, 1, 5.00), (v_id, 13, 1, 2.50);
    UPDATE pedido SET total = 7.50 WHERE id = v_id;
END $$;

-- 2.5 Mesas ocupadas por los pedidos activos
UPDATE mesa SET estado = 'ocupada' WHERE id IN (2, 3);
