-- ============================================================================
-- 03_cursores.sql — 10 implementaciones con cursores explícitos (PL/pgSQL)
-- Cada cursor se implementa dentro de una función que devuelve una tabla, así
-- el resultado se ve como filas en el Editor SQL de Supabase (los RAISE NOTICE
-- no siempre se muestran). Patrón: DECLARE → OPEN → FETCH en LOOP → CLOSE.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- CURSOR 01: cur_pedidos_demorados
-- Propósito : evaluar cada pedido activo de cocina contra un tiempo límite.
-- Por qué cursor: la decisión (normal / atención / crítico) se toma pedido por
-- pedido, en orden de llegada.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_pedidos_demorados(p_minutos INT DEFAULT 20)
RETURNS TABLE (pedido_id INT, estado VARCHAR, mesa INT, minutos_espera NUMERIC, nivel TEXT)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT pe.id, pe.estado, pe.mesa_id, pe.creado_en
        FROM pedido pe
        WHERE pe.estado IN ('pendiente', 'en_preparacion')
        ORDER BY pe.creado_en;
    r RECORD;
BEGIN
    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;
        pedido_id      := r.id;
        estado         := r.estado;
        mesa           := r.mesa_id;
        minutos_espera := ROUND(EXTRACT(EPOCH FROM (now() - r.creado_en)) / 60, 1);
        nivel := CASE
                    WHEN minutos_espera > p_minutos     THEN 'CRÍTICO'
                    WHEN minutos_espera > p_minutos / 2 THEN 'ATENCIÓN'
                    ELSE 'NORMAL'
                 END;
        RETURN NEXT;
    END LOOP;
    CLOSE c;
END;
$$;

-- ----------------------------------------------------------------------------
-- CURSOR 02: cur_ventas_acumuladas_dia
-- Propósito : listar las facturas de un día con el total acumulado corriente.
-- Por qué cursor: el acumulado depende del orden y del valor de la fila anterior.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_ventas_acumuladas_dia(p_fecha DATE)
RETURNS TABLE (factura_id INT, hora TIME, forma_pago VARCHAR, total NUMERIC, acumulado NUMERIC)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT f.id, f.emitida_en, f.forma_pago, f.total
        FROM factura f
        WHERE (f.emitida_en AT TIME ZONE 'America/Guayaquil')::DATE = p_fecha
        ORDER BY f.emitida_en;
    r RECORD;
    v_acum NUMERIC := 0;
BEGIN
    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;
        v_acum     := v_acum + r.total;
        factura_id := r.id;
        hora       := (r.emitida_en AT TIME ZONE 'America/Guayaquil')::TIME(0);
        forma_pago := r.forma_pago;
        total      := r.total;
        acumulado  := v_acum;
        RETURN NEXT;
    END LOOP;
    CLOSE c;
END;
$$;

-- ----------------------------------------------------------------------------
-- CURSOR 03: cur_ingredientes_criticos
-- Propósito : generar la lista de compras: ingredientes en nivel crítico o bajo
-- y la cantidad sugerida para reponer hasta 3 veces el stock mínimo.
-- Por qué cursor: cada ingrediente tiene su propio mínimo y su propio cálculo.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_ingredientes_criticos()
RETURNS TABLE (ingrediente VARCHAR, unidad VARCHAR, stock_actual NUMERIC, stock_minimo NUMERIC, nivel TEXT, cantidad_sugerida NUMERIC)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT i.id, i.nombre, i.unidad, i.stock_actual, i.stock_minimo
        FROM ingrediente i
        ORDER BY i.nombre;
    r RECORD;
BEGIN
    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;
        nivel := fn_nivel_stock(r.id);
        IF nivel IN ('agotado', 'crítico', 'bajo') THEN
            ingrediente       := r.nombre;
            unidad            := r.unidad;
            stock_actual      := r.stock_actual;
            stock_minimo      := r.stock_minimo;
            cantidad_sugerida := (r.stock_minimo * 3) - r.stock_actual;
            RETURN NEXT;
        END IF;
    END LOOP;
    CLOSE c;
END;
$$;

-- ----------------------------------------------------------------------------
-- CURSOR 04: cur_clasificar_clientes
-- Propósito : recorrer todos los clientes y asignar su categoría (nuevo,
-- regular, frecuente) según sus reservas cumplidas.
-- Por qué cursor: se invoca una función de clasificación por cada cliente.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_clasificar_clientes()
RETURNS TABLE (cliente_id INT, nombre_completo TEXT, reservas_cumplidas BIGINT, clasificacion TEXT)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT cl.id, pe.nombres || ' ' || pe.apellidos AS nombre
        FROM cliente cl
        JOIN persona pe ON pe.id = cl.persona_id
        ORDER BY cl.id;
    r RECORD;
BEGIN
    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;
        cliente_id      := r.id;
        nombre_completo := r.nombre;
        SELECT COUNT(*) INTO reservas_cumplidas
        FROM reserva rs WHERE rs.cliente_id = r.id AND rs.estado = 'cumplida';
        clasificacion   := fn_clasificar_cliente(r.id);
        RETURN NEXT;
    END LOOP;
    CLOSE c;
END;
$$;

-- ----------------------------------------------------------------------------
-- CURSOR 05: cur_proyeccion_stock
-- Propósito : estimar cuántos días de autonomía tiene cada ingrediente con base
-- en su consumo promedio diario (ventas × receta) de los últimos N días.
-- Por qué cursor: el consumo se calcula con una consulta distinta por ingrediente.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_proyeccion_stock(p_dias INT DEFAULT 14)
RETURNS TABLE (ingrediente VARCHAR, stock_actual NUMERIC, consumo_diario NUMERIC, dias_autonomia NUMERIC, riesgo TEXT)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT i.id, i.nombre, i.stock_actual FROM ingrediente i ORDER BY i.nombre;
    r RECORD;
    v_consumo NUMERIC;
BEGIN
    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;

        SELECT COALESCE(SUM(d.cantidad * pi.cantidad_por_plato), 0) / p_dias INTO v_consumo
        FROM detalle_pedido d
        JOIN pedido pe ON pe.id = d.pedido_id
        JOIN plato_ingrediente pi ON pi.plato_id = d.plato_id
        WHERE pi.ingrediente_id = r.id
          AND pe.estado <> 'cancelado'
          AND pe.creado_en >= now() - (p_dias || ' days')::INTERVAL;

        ingrediente    := r.nombre;
        stock_actual   := r.stock_actual;
        consumo_diario := ROUND(v_consumo, 2);
        IF v_consumo > 0 THEN
            dias_autonomia := ROUND(r.stock_actual / v_consumo, 1);
            riesgo := CASE WHEN dias_autonomia < 3 THEN 'ALTO'
                           WHEN dias_autonomia < 7 THEN 'MEDIO'
                           ELSE 'BAJO' END;
        ELSE
            dias_autonomia := NULL;
            riesgo := 'SIN CONSUMO';
        END IF;
        RETURN NEXT;
    END LOOP;
    CLOSE c;
END;
$$;

-- ----------------------------------------------------------------------------
-- CURSOR 06: cur_promedio_ventas_dia_semana
-- Propósito : promedio de ventas por día de la semana y su clasificación frente
-- al promedio general (insumo para las predicciones de demanda).
-- Por qué cursor: cada día de la semana se compara contra el promedio global.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_promedio_ventas_dia_semana()
RETURNS TABLE (dia_semana TEXT, dias_considerados BIGINT, promedio_ventas NUMERIC, nivel TEXT)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT x.dow, COUNT(*) AS dias, AVG(x.venta_dia) AS promedio
        FROM (
            SELECT EXTRACT(DOW FROM (f.emitida_en AT TIME ZONE 'America/Guayaquil'))::INT AS dow,
                   (f.emitida_en AT TIME ZONE 'America/Guayaquil')::DATE AS dia,
                   SUM(f.total) AS venta_dia
            FROM factura f
            GROUP BY 1, 2
        ) x
        GROUP BY x.dow
        ORDER BY (x.dow + 6) % 7;            -- lunes primero
    r RECORD;
    v_global NUMERIC;
    v_nombres TEXT[] := ARRAY['Domingo','Lunes','Martes','Miércoles','Jueves','Viernes','Sábado'];
BEGIN
    SELECT AVG(t.venta) INTO v_global FROM (
        SELECT SUM(f.total) AS venta
        FROM factura f
        GROUP BY (f.emitida_en AT TIME ZONE 'America/Guayaquil')::DATE
    ) t;

    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;
        dia_semana        := v_nombres[r.dow + 1];
        dias_considerados := r.dias;
        promedio_ventas   := ROUND(r.promedio, 2);
        nivel := CASE WHEN r.promedio > v_global * 1.2 THEN 'PICO'
                      WHEN r.promedio < v_global * 0.8 THEN 'BAJO'
                      ELSE 'NORMAL' END;
        RETURN NEXT;
    END LOOP;
    CLOSE c;
END;
$$;

-- ----------------------------------------------------------------------------
-- CURSOR 07: cur_platos_baja_rotacion
-- Propósito : identificar platos activos con pocas ventas en los últimos N días.
-- Por qué cursor: se evalúa plato por plato contra un umbral de unidades.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_platos_baja_rotacion(p_dias INT DEFAULT 7, p_umbral INT DEFAULT 25)
RETURNS TABLE (plato VARCHAR, categoria VARCHAR, unidades_vendidas BIGINT, estado_rotacion TEXT)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT p.id, p.nombre, cm.nombre AS categoria
        FROM plato p
        JOIN categoria_menu cm ON cm.id = p.categoria_id
        WHERE p.activo
        ORDER BY p.nombre;
    r RECORD;
BEGIN
    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;

        SELECT COALESCE(SUM(d.cantidad), 0) INTO unidades_vendidas
        FROM detalle_pedido d
        JOIN pedido pe ON pe.id = d.pedido_id
        WHERE d.plato_id = r.id
          AND pe.estado <> 'cancelado'
          AND pe.creado_en >= now() - (p_dias || ' days')::INTERVAL;

        plato     := r.nombre;
        categoria := r.categoria;
        estado_rotacion := CASE WHEN unidades_vendidas = 0        THEN 'SIN VENTAS'
                                WHEN unidades_vendidas < p_umbral THEN 'BAJA ROTACIÓN'
                                ELSE 'NORMAL' END;
        RETURN NEXT;
    END LOOP;
    CLOSE c;
END;
$$;

-- ----------------------------------------------------------------------------
-- CURSOR 08: cur_uso_mesas
-- Propósito : medir cuánto se usa cada mesa en un rango de fechas (pedidos,
-- ventas) y compararla con el promedio de todas las mesas.
-- Por qué cursor: cada mesa requiere su propia agregación y comparación.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_uso_mesas(p_desde DATE, p_hasta DATE)
RETURNS TABLE (mesa INT, zona VARCHAR, total_pedidos BIGINT, ventas NUMERIC, uso TEXT)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT m.id, m.numero, m.zona FROM mesa m ORDER BY m.numero;
    r RECORD;
    v_promedio NUMERIC;
BEGIN
    SELECT COUNT(*)::NUMERIC / NULLIF((SELECT COUNT(*) FROM mesa), 0) INTO v_promedio
    FROM pedido pe
    WHERE pe.mesa_id IS NOT NULL AND pe.estado <> 'cancelado'
      AND (pe.creado_en AT TIME ZONE 'America/Guayaquil')::DATE BETWEEN p_desde AND p_hasta;

    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;

        SELECT COUNT(*), COALESCE(SUM(pe.total), 0) INTO total_pedidos, ventas
        FROM pedido pe
        WHERE pe.mesa_id = r.id AND pe.estado <> 'cancelado'
          AND (pe.creado_en AT TIME ZONE 'America/Guayaquil')::DATE BETWEEN p_desde AND p_hasta;

        mesa := r.numero;
        zona := r.zona;
        uso  := CASE WHEN total_pedidos > v_promedio * 1.1 THEN 'ALTO'
                     WHEN total_pedidos < v_promedio * 0.9 THEN 'BAJO'
                     ELSE 'PROMEDIO' END;
        RETURN NEXT;
    END LOOP;
    CLOSE c;
END;
$$;

-- ----------------------------------------------------------------------------
-- CURSOR 09: cur_pedidos_sin_factura
-- Propósito : detectar pedidos entregados que aún no se facturaron y calcular
-- el valor acumulado pendiente de cobro.
-- Por qué cursor: se recorre pedido por pedido acumulando el monto pendiente.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_pedidos_sin_factura()
RETURNS TABLE (pedido_id INT, tipo VARCHAR, mesa INT, horas_sin_facturar NUMERIC, total NUMERIC, acumulado_pendiente NUMERIC)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT pe.id, pe.tipo, pe.mesa_id, pe.creado_en, pe.total
        FROM pedido pe
        WHERE pe.estado = 'entregado'
          AND NOT EXISTS (SELECT 1 FROM factura f WHERE f.pedido_id = pe.id)
        ORDER BY pe.creado_en;
    r RECORD;
    v_acum NUMERIC := 0;
BEGIN
    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;
        v_acum := v_acum + r.total;
        pedido_id           := r.id;
        tipo                := r.tipo;
        mesa                := r.mesa_id;
        horas_sin_facturar  := ROUND(EXTRACT(EPOCH FROM (now() - r.creado_en)) / 3600, 1);
        total               := r.total;
        acumulado_pendiente := v_acum;
        RETURN NEXT;
    END LOOP;
    CLOSE c;
END;
$$;

-- ----------------------------------------------------------------------------
-- CURSOR 10: cur_cerrar_reservas_vencidas
-- Propósito : procesamiento por lotes: las reservas 'activa' cuya fecha ya pasó
-- se marcan como 'cancelada' con asistio = FALSE (no-show).
-- Por qué cursor: cursor actualizable (FOR UPDATE ... WHERE CURRENT OF) para
-- modificar cada fila exactamente en la posición que se está leyendo.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION cur_cerrar_reservas_vencidas()
RETURNS TABLE (reserva_id INT, cliente_id INT, fecha DATE, hora TIME, accion TEXT)
LANGUAGE plpgsql AS $$
DECLARE
    c CURSOR FOR
        SELECT r.id, r.cliente_id, r.fecha, r.hora_inicio
        FROM reserva r
        WHERE r.estado = 'activa'
          AND r.fecha < (now() AT TIME ZONE 'America/Guayaquil')::DATE
        ORDER BY r.fecha, r.hora_inicio
        FOR UPDATE;
    r RECORD;
BEGIN
    OPEN c;
    LOOP
        FETCH c INTO r;
        EXIT WHEN NOT FOUND;

        UPDATE reserva SET estado = 'cancelada', asistio = FALSE WHERE CURRENT OF c;

        reserva_id := r.id;
        cliente_id := r.cliente_id;
        fecha      := r.fecha;
        hora       := r.hora_inicio;
        accion     := 'Cancelada por inasistencia (no-show)';
        RETURN NEXT;
    END LOOP;
    CLOSE c;
END;
$$;
