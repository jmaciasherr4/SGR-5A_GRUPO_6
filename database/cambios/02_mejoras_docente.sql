-- ============================================================================
-- database/cambios/02_mejoras_docente.sql
-- Mejoras pedidas por el docente en la revisión del primer corte:
--   1) Correo del cliente (persona.correo) para enviar el comprobante.
--   2) Pagos mixtos: una factura puede pagarse con varias formas de pago
--      (tabla factura_pago). factura.forma_pago pasa a admitir 'mixto'.
--   3) sp_generar_factura recibe ahora los pagos como JSON (se reemplaza la
--      firma anterior, por lo que los 10 procedimientos siguen siendo 10).
--   4) vw_ventas_forma_pago, vw_facturacion_detallada y sp_cierre_diario se
--      actualizan para leer los pagos (mismas columnas, misma firma).
--   5) Nuevos parámetros configurables (tolerancia de reservas, comprobante por
--      correo y frecuencia de actualización de pantallas).
-- Es idempotente. Ejecutar al final de la carga (después de programables/07).
-- NOTA: redefine sp_generar_factura respecto de programables/05_procedimientos.sql;
--       la versión vigente es la de este archivo.
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 1) Correo del cliente
-- ---------------------------------------------------------------------------
ALTER TABLE persona ADD COLUMN IF NOT EXISTS correo VARCHAR(150) NULL;

ALTER TABLE persona DROP CONSTRAINT IF EXISTS persona_correo_check;
ALTER TABLE persona ADD CONSTRAINT persona_correo_check
    CHECK (correo IS NULL OR correo ~* '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$');

-- ---------------------------------------------------------------------------
-- 2) Pagos mixtos
-- ---------------------------------------------------------------------------
DO $$
DECLARE v_nombre TEXT;
BEGIN
    FOR v_nombre IN
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'factura'::regclass AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%forma_pago%'
    LOOP
        EXECUTE format('ALTER TABLE factura DROP CONSTRAINT %I', v_nombre);
    END LOOP;
END $$;

ALTER TABLE factura ADD CONSTRAINT factura_forma_pago_check
    CHECK (forma_pago IN ('efectivo', 'tarjeta', 'transferencia', 'mixto'));

CREATE TABLE IF NOT EXISTS factura_pago (
    id SERIAL PRIMARY KEY,
    factura_id INT NOT NULL REFERENCES factura(id) ON DELETE RESTRICT,
    forma_pago VARCHAR(20) NOT NULL CHECK (forma_pago IN ('efectivo', 'tarjeta', 'transferencia')),
    monto NUMERIC(10,2) NOT NULL CHECK (monto > 0)
);
CREATE INDEX IF NOT EXISTS idx_factura_pago_factura ON factura_pago(factura_id);

-- Facturas existentes: un pago por factura con su forma de pago original
INSERT INTO factura_pago (factura_id, forma_pago, monto)
SELECT f.id, f.forma_pago, f.total
FROM factura f
WHERE f.forma_pago IN ('efectivo', 'tarjeta', 'transferencia')
  AND f.total > 0
  AND NOT EXISTS (SELECT 1 FROM factura_pago fp WHERE fp.factura_id = f.id);

-- ---------------------------------------------------------------------------
-- 3) sp_generar_factura con pagos en JSON
--    Ejemplo: '[{"forma_pago":"efectivo","monto":10.00},{"forma_pago":"tarjeta","monto":5.50}]'
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_generar_factura(INT, INT, VARCHAR);

CREATE OR REPLACE PROCEDURE sp_generar_factura(
    p_pedido_id INT,
    p_cajero_id INT,
    p_pagos     JSONB
)
LANGUAGE plpgsql AS $$
DECLARE
    v_total      NUMERIC(10,2);
    v_factura_id INT;
    v_suma       NUMERIC(10,2);
    v_formas     INT;
    v_forma      VARCHAR(20);
BEGIN
    SELECT total INTO v_total FROM pedido WHERE id = p_pedido_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'El pedido % no existe', p_pedido_id;
    END IF;
    IF EXISTS (SELECT 1 FROM factura WHERE pedido_id = p_pedido_id) THEN
        RAISE EXCEPTION 'El pedido % ya fue facturado', p_pedido_id;
    END IF;

    IF p_pagos IS NULL OR jsonb_typeof(p_pagos) <> 'array' OR jsonb_array_length(p_pagos) = 0 THEN
        RAISE EXCEPTION 'Debe indicar al menos una forma de pago';
    END IF;

    IF EXISTS (
        SELECT 1 FROM jsonb_to_recordset(p_pagos) AS x(forma_pago TEXT, monto NUMERIC)
        WHERE x.forma_pago IS NULL
           OR x.forma_pago NOT IN ('efectivo', 'tarjeta', 'transferencia')
    ) THEN
        RAISE EXCEPTION 'Forma de pago inválida: use efectivo, tarjeta o transferencia';
    END IF;

    IF EXISTS (
        SELECT 1 FROM jsonb_to_recordset(p_pagos) AS x(forma_pago TEXT, monto NUMERIC)
        WHERE x.monto IS NULL OR ROUND(x.monto, 2) <= 0
    ) THEN
        RAISE EXCEPTION 'Cada pago debe tener un monto mayor que cero';
    END IF;

    SELECT SUM(ROUND(x.monto, 2)), COUNT(DISTINCT x.forma_pago), MIN(x.forma_pago)
    INTO v_suma, v_formas, v_forma
    FROM jsonb_to_recordset(p_pagos) AS x(forma_pago TEXT, monto NUMERIC);

    IF v_suma <> v_total THEN
        RAISE EXCEPTION 'La suma de los pagos (%) no coincide con el total del pedido (%)', v_suma, v_total;
    END IF;

    IF v_formas > 1 THEN
        v_forma := 'mixto';
    END IF;

    INSERT INTO factura (pedido_id, usuario_id, total, forma_pago)
    VALUES (p_pedido_id, p_cajero_id, v_total, v_forma)     -- el trigger valida estado, total y rol
    RETURNING id INTO v_factura_id;

    INSERT INTO factura_pago (factura_id, forma_pago, monto)
    SELECT v_factura_id, x.forma_pago, ROUND(x.monto, 2)
    FROM jsonb_to_recordset(p_pagos) AS x(forma_pago TEXT, monto NUMERIC);

    RAISE NOTICE 'Factura % emitida por $% (forma de pago: %)', v_factura_id, v_total, v_forma;
END;
$$;

-- ---------------------------------------------------------------------------
-- 4) Vistas y cierre diario leyendo los pagos
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_ventas_forma_pago AS
SELECT fp.forma_pago,
       COUNT(DISTINCT fp.factura_id) AS facturas,
       SUM(fp.monto)                 AS total_ventas,
       ROUND(100 * SUM(fp.monto) / SUM(SUM(fp.monto)) OVER (), 2) AS porcentaje
FROM factura_pago fp
GROUP BY fp.forma_pago
ORDER BY total_ventas DESC;

CREATE OR REPLACE VIEW vw_facturacion_detallada AS
SELECT f.id AS factura,
       f.emitida_en AT TIME ZONE 'America/Guayaquil' AS emitida_local,
       pe.id AS pedido,
       pe.tipo,
       m.numero AS mesa,
       pc.nombres || ' ' || pc.apellidos AS cajero,
       pm.nombres || ' ' || pm.apellidos AS mesero,
       f.forma_pago,
       f.total,
       (SELECT STRING_AGG(fp.forma_pago || ': $' || fp.monto, ' + ' ORDER BY fp.id)
          FROM factura_pago fp WHERE fp.factura_id = f.id) AS detalle_pagos
FROM factura f
JOIN pedido pe   ON pe.id = f.pedido_id
LEFT JOIN mesa m ON m.id = pe.mesa_id
JOIN usuario uc  ON uc.id = f.usuario_id
JOIN persona pc  ON pc.id = uc.persona_id
JOIN usuario um  ON um.id = pe.usuario_id
JOIN persona pm  ON pm.id = um.persona_id;

CREATE OR REPLACE PROCEDURE sp_cierre_diario(p_fecha DATE DEFAULT (now() AT TIME ZONE 'America/Guayaquil')::DATE)
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO cierre_diario (fecha, total_pedidos, total_ventas, ticket_promedio,
                               ventas_efectivo, ventas_tarjeta, ventas_transferencia)
    SELECT p_fecha,
           (SELECT COUNT(*) FROM factura f
             WHERE (f.emitida_en AT TIME ZONE 'America/Guayaquil')::DATE = p_fecha),
           COALESCE((SELECT SUM(f.total) FROM factura f
             WHERE (f.emitida_en AT TIME ZONE 'America/Guayaquil')::DATE = p_fecha), 0),
           COALESCE((SELECT ROUND(AVG(f.total), 2) FROM factura f
             WHERE (f.emitida_en AT TIME ZONE 'America/Guayaquil')::DATE = p_fecha), 0),
           COALESCE(SUM(fp.monto) FILTER (WHERE fp.forma_pago = 'efectivo'), 0),
           COALESCE(SUM(fp.monto) FILTER (WHERE fp.forma_pago = 'tarjeta'), 0),
           COALESCE(SUM(fp.monto) FILTER (WHERE fp.forma_pago = 'transferencia'), 0)
    FROM factura f
    JOIN factura_pago fp ON fp.factura_id = f.id
    WHERE (f.emitida_en AT TIME ZONE 'America/Guayaquil')::DATE = p_fecha
    ON CONFLICT (fecha) DO UPDATE
    SET total_pedidos        = EXCLUDED.total_pedidos,
        total_ventas         = EXCLUDED.total_ventas,
        ticket_promedio      = EXCLUDED.ticket_promedio,
        ventas_efectivo      = EXCLUDED.ventas_efectivo,
        ventas_tarjeta       = EXCLUDED.ventas_tarjeta,
        ventas_transferencia = EXCLUDED.ventas_transferencia,
        generado_en          = now();
END;
$$;

-- ---------------------------------------------------------------------------
-- 5) Parámetros configurables nuevos (aparecen solos en Configuración > Parámetros)
-- ---------------------------------------------------------------------------
INSERT INTO configuracion (clave, valor, tipo, grupo, etiqueta, orden) VALUES
    ('minutos_tolerancia_reserva', '15', 'numero',   'parametros', 'Minutos de tolerancia antes de alertar una reserva no atendida', 4),
    ('enviar_comprobante',         'true', 'booleano', 'parametros', 'Enviar comprobante por correo al facturar (si hay correo)', 5),
    ('refresco_cocina_segundos',   '15', 'numero',   'parametros', 'Segundos entre actualizaciones del tablero de cocina', 6),
    ('refresco_panel_segundos',    '30', 'numero',   'parametros', 'Segundos entre actualizaciones de las alertas del panel principal', 7)
ON CONFLICT (clave) DO NOTHING;
