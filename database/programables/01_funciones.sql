-- ============================================================================
-- 01_funciones.sql — 10 funciones definidas por el usuario
-- Proyecto: Sistema Web de Gestión de Restaurante (SGR-5A_GRUPO_6)
-- Orden de ejecución: después de 00_preparacion.sql
-- ============================================================================

-- ----------------------------------------------------------------------------
-- FUNCIÓN 01: fn_subtotal_pedido
-- Suma (cantidad * precio_unitario) de todos los ítems de un pedido.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_subtotal_pedido(p_pedido_id INT)
RETURNS NUMERIC(10,2)
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(SUM(cantidad * precio_unitario), 0)::NUMERIC(10,2)
    FROM detalle_pedido
    WHERE pedido_id = p_pedido_id;
$$;

-- ----------------------------------------------------------------------------
-- FUNCIÓN 02: fn_calcular_iva
-- Calcula el IVA de un monto. Tasa parametrizable (15 % por defecto).
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_calcular_iva(p_monto NUMERIC, p_tasa NUMERIC DEFAULT 15)
RETURNS NUMERIC(10,2)
LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF p_monto IS NULL OR p_monto < 0 THEN
        RAISE EXCEPTION 'El monto debe ser un valor no negativo';
    END IF;
    IF p_tasa < 0 OR p_tasa > 100 THEN
        RAISE EXCEPTION 'La tasa de IVA debe estar entre 0 y 100';
    END IF;
    RETURN ROUND(p_monto * p_tasa / 100, 2);
END;
$$;

-- ----------------------------------------------------------------------------
-- FUNCIÓN 03: fn_desglose_pedido
-- Devuelve subtotal, IVA y total de un pedido (usa las funciones 01 y 02).
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_desglose_pedido(p_pedido_id INT, p_tasa_iva NUMERIC DEFAULT 15)
RETURNS TABLE (subtotal NUMERIC(10,2), iva NUMERIC(10,2), total NUMERIC(10,2))
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_subtotal NUMERIC(10,2);
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pedido WHERE id = p_pedido_id) THEN
        RAISE EXCEPTION 'El pedido % no existe', p_pedido_id;
    END IF;
    v_subtotal := fn_subtotal_pedido(p_pedido_id);
    subtotal := v_subtotal;
    iva      := fn_calcular_iva(v_subtotal, p_tasa_iva);
    total    := v_subtotal + iva;
    RETURN NEXT;
END;
$$;

-- ----------------------------------------------------------------------------
-- FUNCIÓN 04: fn_mesa_disponible
-- Indica si una mesa puede usarse en una fecha/hora: no debe estar ocupada
-- ahora (si la fecha es hoy) ni tener una reserva activa a menos de 2 horas.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_mesa_disponible(
    p_mesa_id INT,
    p_fecha   DATE DEFAULT (now() AT TIME ZONE 'America/Guayaquil')::DATE,
    p_hora    TIME DEFAULT (now() AT TIME ZONE 'America/Guayaquil')::TIME
)
RETURNS BOOLEAN
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_estado VARCHAR(20);
BEGIN
    SELECT estado INTO v_estado FROM mesa WHERE id = p_mesa_id;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    IF p_fecha = (now() AT TIME ZONE 'America/Guayaquil')::DATE AND v_estado = 'ocupada' THEN
        RETURN FALSE;
    END IF;

    RETURN NOT EXISTS (
        SELECT 1 FROM reserva r
        WHERE r.mesa_id = p_mesa_id
          AND r.fecha = p_fecha
          AND r.estado = 'activa'
          AND ABS(EXTRACT(EPOCH FROM (r.hora_inicio - p_hora))) < 7200
    );
END;
$$;

-- ----------------------------------------------------------------------------
-- FUNCIÓN 05: fn_tiempo_preparacion
-- Tiempo que tardó cocina: desde 'en_preparacion' hasta 'listo' (historial).
-- Devuelve NULL si el pedido aún no completó ambas etapas.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_tiempo_preparacion(p_pedido_id INT)
RETURNS INTERVAL
LANGUAGE sql STABLE AS $$
    SELECT MAX(cambiado_en) FILTER (WHERE estado = 'listo')
         - MIN(cambiado_en) FILTER (WHERE estado = 'en_preparacion')
    FROM historial_estado_pedido
    WHERE pedido_id = p_pedido_id;
$$;

-- ----------------------------------------------------------------------------
-- FUNCIÓN 06: fn_stock_suficiente
-- Verifica si hay ingredientes suficientes para preparar N unidades de un plato
-- según su receta (plato_ingrediente). Platos sin receta se consideran disponibles.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_stock_suficiente(p_plato_id INT, p_cantidad INT)
RETURNS BOOLEAN
LANGUAGE sql STABLE AS $$
    SELECT NOT EXISTS (
        SELECT 1
        FROM plato_ingrediente pi
        JOIN ingrediente i ON i.id = pi.ingrediente_id
        WHERE pi.plato_id = p_plato_id
          AND i.stock_actual < pi.cantidad_por_plato * p_cantidad
    );
$$;

-- ----------------------------------------------------------------------------
-- FUNCIÓN 07: fn_ventas_por_fecha
-- Total facturado en una fecha (zona horaria de Guayaquil).
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_ventas_por_fecha(p_fecha DATE)
RETURNS NUMERIC(12,2)
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(SUM(total), 0)::NUMERIC(12,2)
    FROM factura
    WHERE (emitida_en AT TIME ZONE 'America/Guayaquil')::DATE = p_fecha;
$$;

-- ----------------------------------------------------------------------------
-- FUNCIÓN 08: fn_platos_mas_vendidos
-- Ranking de platos por unidades vendidas en un rango de fechas.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_platos_mas_vendidos(p_desde DATE, p_hasta DATE, p_limite INT DEFAULT 5)
RETURNS TABLE (plato_id INT, plato VARCHAR, unidades BIGINT, ingresos NUMERIC(12,2))
LANGUAGE sql STABLE AS $$
    SELECT p.id, p.nombre, SUM(d.cantidad)::BIGINT, SUM(d.cantidad * d.precio_unitario)::NUMERIC(12,2)
    FROM detalle_pedido d
    JOIN pedido pe ON pe.id = d.pedido_id
    JOIN plato  p  ON p.id  = d.plato_id
    WHERE pe.estado <> 'cancelado'
      AND (pe.creado_en AT TIME ZONE 'America/Guayaquil')::DATE BETWEEN p_desde AND p_hasta
    GROUP BY p.id, p.nombre
    ORDER BY SUM(d.cantidad) DESC, p.nombre
    LIMIT p_limite;
$$;

-- ----------------------------------------------------------------------------
-- FUNCIÓN 09: fn_clasificar_cliente
-- Clasifica al cliente según sus reservas cumplidas:
--   0 = 'nuevo', 1-2 = 'regular', 3 o más = 'frecuente'.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_clasificar_cliente(p_cliente_id INT)
RETURNS TEXT
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_cumplidas INT;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM cliente WHERE id = p_cliente_id) THEN
        RETURN NULL;
    END IF;

    SELECT COUNT(*) INTO v_cumplidas
    FROM reserva
    WHERE cliente_id = p_cliente_id AND estado = 'cumplida';

    RETURN CASE
        WHEN v_cumplidas >= 3 THEN 'frecuente'
        WHEN v_cumplidas >= 1 THEN 'regular'
        ELSE 'nuevo'
    END;
END;
$$;

-- ----------------------------------------------------------------------------
-- FUNCIÓN 10: fn_nivel_stock
-- Clasifica el stock de un ingrediente: agotado, crítico, bajo o normal.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_nivel_stock(p_ingrediente_id INT)
RETURNS TEXT
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_actual NUMERIC;
    v_minimo NUMERIC;
BEGIN
    SELECT stock_actual, stock_minimo INTO v_actual, v_minimo
    FROM ingrediente WHERE id = p_ingrediente_id;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    RETURN CASE
        WHEN v_actual = 0               THEN 'agotado'
        WHEN v_actual <= v_minimo       THEN 'crítico'
        WHEN v_actual <= v_minimo * 1.5 THEN 'bajo'
        ELSE 'normal'
    END;
END;
$$;
