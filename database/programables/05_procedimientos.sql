-- ============================================================================
-- 05_procedimientos.sql — 10 procedimientos almacenados (PL/pgSQL)
-- Se invocan con CALL. sp_registrar_cliente y sp_abrir_pedido devuelven el id
-- generado mediante un parámetro INOUT (al final, con DEFAULT NULL); los demás
-- informan con RAISE NOTICE.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 01: sp_registrar_cliente
-- Crea la persona y el cliente en una sola operación, validando los datos.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_registrar_cliente(
    p_nombres   VARCHAR,
    p_apellidos VARCHAR,
    p_documento VARCHAR,
    p_telefono  VARCHAR DEFAULT NULL,
    INOUT p_cliente_id INT DEFAULT NULL
)
LANGUAGE plpgsql AS $$
DECLARE
    v_persona_id INT;
BEGIN
    IF COALESCE(TRIM(p_nombres), '') = '' OR COALESCE(TRIM(p_apellidos), '') = '' THEN
        RAISE EXCEPTION 'Nombres y apellidos son obligatorios';
    END IF;
    IF p_documento !~ '^[0-9]{10}$' THEN
        RAISE EXCEPTION 'El documento debe tener exactamente 10 dígitos numéricos';
    END IF;
    IF EXISTS (SELECT 1 FROM persona WHERE documento = p_documento) THEN
        RAISE EXCEPTION 'Ya existe una persona registrada con el documento %', p_documento;
    END IF;

    INSERT INTO persona (nombres, apellidos, documento, telefono)
    VALUES (TRIM(p_nombres), TRIM(p_apellidos), p_documento, p_telefono)
    RETURNING id INTO v_persona_id;

    INSERT INTO cliente (persona_id) VALUES (v_persona_id) RETURNING id INTO p_cliente_id;
END;
$$;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 02: sp_crear_reserva
-- Registra una reserva validando cliente, fecha, capacidad y disponibilidad.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_crear_reserva(
    p_cliente_id INT,
    p_mesa_id    INT,
    p_fecha      DATE,
    p_hora       TIME,
    p_personas   INT
)
LANGUAGE plpgsql AS $$
DECLARE
    v_capacidad INT;
    v_reserva_id INT;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM cliente WHERE id = p_cliente_id) THEN
        RAISE EXCEPTION 'El cliente % no existe', p_cliente_id;
    END IF;
    IF p_fecha < (now() AT TIME ZONE 'America/Guayaquil')::DATE THEN
        RAISE EXCEPTION 'No se puede reservar en una fecha pasada';
    END IF;

    SELECT capacidad INTO v_capacidad FROM mesa WHERE id = p_mesa_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'La mesa % no existe', p_mesa_id;
    END IF;
    IF p_personas > v_capacidad THEN
        RAISE EXCEPTION 'La mesa % tiene capacidad para % personas (se solicitaron %)', p_mesa_id, v_capacidad, p_personas;
    END IF;
    IF NOT fn_mesa_disponible(p_mesa_id, p_fecha, p_hora) THEN
        RAISE EXCEPTION 'La mesa % no está disponible el % a las %', p_mesa_id, p_fecha, p_hora;
    END IF;

    INSERT INTO reserva (cliente_id, mesa_id, fecha, hora_inicio, num_personas)
    VALUES (p_cliente_id, p_mesa_id, p_fecha, p_hora, p_personas)
    RETURNING id INTO v_reserva_id;

    RAISE NOTICE 'Reserva % creada correctamente', v_reserva_id;
END;
$$;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 03: sp_registrar_asistencia
-- Cierra una reserva activa: 'cumplida' si el cliente asistió, 'cancelada' si no.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_registrar_asistencia(p_reserva_id INT, p_asistio BOOLEAN)
LANGUAGE plpgsql AS $$
DECLARE
    v_estado VARCHAR(20);
BEGIN
    SELECT estado INTO v_estado FROM reserva WHERE id = p_reserva_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'La reserva % no existe', p_reserva_id;
    END IF;
    IF v_estado <> 'activa' THEN
        RAISE EXCEPTION 'La reserva % ya fue cerrada (estado: %)', p_reserva_id, v_estado;
    END IF;

    UPDATE reserva
    SET estado  = CASE WHEN p_asistio THEN 'cumplida' ELSE 'cancelada' END,
        asistio = p_asistio
    WHERE id = p_reserva_id;
END;
$$;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 04: sp_abrir_pedido
-- Abre un pedido validando usuario (mesero/administrador), tipo, mesa y aforo.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_abrir_pedido(
    p_usuario_id INT,
    p_tipo       VARCHAR,
    p_mesa_id    INT,
    p_comensales INT,
    INOUT p_pedido_id INT DEFAULT NULL
)
LANGUAGE plpgsql AS $$
DECLARE
    v_rol    VARCHAR(50);
    v_activo BOOLEAN;
    v_mesa   RECORD;
BEGIN
    SELECT r.nombre, u.activo INTO v_rol, v_activo
    FROM usuario u JOIN rol r ON r.id = u.rol_id WHERE u.id = p_usuario_id;
    IF NOT FOUND OR NOT v_activo THEN
        RAISE EXCEPTION 'El usuario % no existe o está inactivo', p_usuario_id;
    END IF;
    IF v_rol NOT IN ('mesero', 'administrador') THEN
        RAISE EXCEPTION 'El rol "%" no puede abrir pedidos', v_rol;
    END IF;

    IF p_tipo = 'mesa' THEN
        SELECT * INTO v_mesa FROM mesa WHERE id = p_mesa_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Un pedido en mesa requiere una mesa válida';
        END IF;
        IF v_mesa.estado = 'ocupada' THEN
            RAISE EXCEPTION 'La mesa % ya está ocupada', v_mesa.numero;
        END IF;
        IF p_comensales > v_mesa.capacidad THEN
            RAISE EXCEPTION 'La mesa % admite máximo % comensales', v_mesa.numero, v_mesa.capacidad;
        END IF;
    ELSIF p_tipo = 'llevar' THEN
        p_mesa_id := NULL;
    ELSE
        RAISE EXCEPTION 'Tipo de pedido inválido: %', p_tipo;
    END IF;

    INSERT INTO pedido (mesa_id, usuario_id, tipo, num_comensales)
    VALUES (p_mesa_id, p_usuario_id, p_tipo, p_comensales)
    RETURNING id INTO p_pedido_id;
END;
$$;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 05: sp_agregar_item_pedido
-- Agrega un plato al pedido; si ya estaba, suma la cantidad. Valida estado del
-- pedido, plato activo y stock antes de modificar.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_agregar_item_pedido(p_pedido_id INT, p_plato_id INT, p_cantidad INT)
LANGUAGE plpgsql AS $$
DECLARE
    v_estado VARCHAR(20);
    v_detalle_id INT;
BEGIN
    IF p_cantidad IS NULL OR p_cantidad <= 0 THEN
        RAISE EXCEPTION 'La cantidad debe ser mayor que cero';
    END IF;

    SELECT estado INTO v_estado FROM pedido WHERE id = p_pedido_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'El pedido % no existe', p_pedido_id;
    END IF;
    IF v_estado <> 'pendiente' THEN
        RAISE EXCEPTION 'El pedido % está "%" y ya no admite cambios', p_pedido_id, v_estado;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM plato WHERE id = p_plato_id AND activo) THEN
        RAISE EXCEPTION 'El plato % no existe o no está activo', p_plato_id;
    END IF;

    SELECT id INTO v_detalle_id FROM detalle_pedido
    WHERE pedido_id = p_pedido_id AND plato_id = p_plato_id;

    IF v_detalle_id IS NULL THEN
        INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad)
        VALUES (p_pedido_id, p_plato_id, p_cantidad);          -- precio lo fija el trigger
    ELSE
        IF NOT fn_stock_suficiente(p_plato_id, p_cantidad + (SELECT cantidad FROM detalle_pedido WHERE id = v_detalle_id)) THEN
            RAISE EXCEPTION 'Stock insuficiente para aumentar la cantidad del plato %', p_plato_id;
        END IF;
        UPDATE detalle_pedido SET cantidad = cantidad + p_cantidad WHERE id = v_detalle_id;
    END IF;
END;
$$;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 06: sp_avanzar_estado_pedido
-- Mueve el pedido al siguiente estado del flujo (informa el nuevo estado con NOTICE).
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_avanzar_estado_pedido(p_pedido_id INT)
LANGUAGE plpgsql AS $$
DECLARE
    v_actual VARCHAR(20);
    v_nuevo  VARCHAR(20);
BEGIN
    SELECT estado INTO v_actual FROM pedido WHERE id = p_pedido_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'El pedido % no existe', p_pedido_id;
    END IF;

    v_nuevo := CASE v_actual
                   WHEN 'pendiente'      THEN 'en_preparacion'
                   WHEN 'en_preparacion' THEN 'listo'
                   WHEN 'listo'          THEN 'entregado'
               END;
    IF v_nuevo IS NULL THEN
        RAISE EXCEPTION 'El pedido % está "%" y no tiene un siguiente estado', p_pedido_id, v_actual;
    END IF;

    UPDATE pedido SET estado = v_nuevo WHERE id = p_pedido_id;   -- disparan los triggers
    RAISE NOTICE 'Pedido % → %', p_pedido_id, v_nuevo;
END;
$$;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 07: sp_cancelar_pedido
-- Cancela un pedido; si ya estaba en cocina devuelve los ingredientes al
-- inventario, y libera la mesa si no tiene otros pedidos abiertos.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_cancelar_pedido(p_pedido_id INT, p_usuario_id INT)
LANGUAGE plpgsql AS $$
DECLARE
    v_estado VARCHAR(20);
    v_mesa   INT;
    r        RECORD;
BEGIN
    SELECT estado, mesa_id INTO v_estado, v_mesa FROM pedido WHERE id = p_pedido_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'El pedido % no existe', p_pedido_id;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM usuario WHERE id = p_usuario_id AND activo) THEN
        RAISE EXCEPTION 'Usuario % inválido', p_usuario_id;
    END IF;

    UPDATE pedido SET estado = 'cancelado' WHERE id = p_pedido_id;   -- el trigger valida la transición

    IF v_estado = 'en_preparacion' THEN
        FOR r IN
            SELECT pi.ingrediente_id, SUM(d.cantidad * pi.cantidad_por_plato) AS consumo
            FROM detalle_pedido d
            JOIN plato_ingrediente pi ON pi.plato_id = d.plato_id
            WHERE d.pedido_id = p_pedido_id
            GROUP BY pi.ingrediente_id
        LOOP
            INSERT INTO movimiento_inventario (ingrediente_id, tipo, cantidad, usuario_id)
            VALUES (r.ingrediente_id, 'entrada', r.consumo, p_usuario_id);
            UPDATE ingrediente SET stock_actual = stock_actual + r.consumo WHERE id = r.ingrediente_id;
        END LOOP;
    END IF;

    IF v_mesa IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM pedido
        WHERE mesa_id = v_mesa AND id <> p_pedido_id
          AND estado IN ('pendiente', 'en_preparacion', 'listo')
    ) THEN
        UPDATE mesa SET estado = 'libre' WHERE id = v_mesa;
    END IF;
END;
$$;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 08: sp_generar_factura
-- Emite la factura de un pedido entregado por el total del pedido.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_generar_factura(
    p_pedido_id  INT,
    p_cajero_id  INT,
    p_forma_pago VARCHAR
)
LANGUAGE plpgsql AS $$
DECLARE
    v_total NUMERIC(10,2);
    v_factura_id INT;
BEGIN
    SELECT total INTO v_total FROM pedido WHERE id = p_pedido_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'El pedido % no existe', p_pedido_id;
    END IF;
    IF EXISTS (SELECT 1 FROM factura WHERE pedido_id = p_pedido_id) THEN
        RAISE EXCEPTION 'El pedido % ya fue facturado', p_pedido_id;
    END IF;

    INSERT INTO factura (pedido_id, usuario_id, total, forma_pago)
    VALUES (p_pedido_id, p_cajero_id, v_total, p_forma_pago)    -- trigger valida estado, total y rol
    RETURNING id INTO v_factura_id;

    RAISE NOTICE 'Factura % emitida por $%', v_factura_id, v_total;
END;
$$;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 09: sp_reponer_ingrediente
-- Registra una compra/entrada de inventario, actualiza el stock y marca como
-- atendidas las alertas si el stock supera el mínimo.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_reponer_ingrediente(p_ingrediente_id INT, p_cantidad NUMERIC, p_usuario_id INT)
LANGUAGE plpgsql AS $$
DECLARE
    v_stock  NUMERIC;
    v_minimo NUMERIC;
BEGIN
    IF p_cantidad IS NULL OR p_cantidad <= 0 THEN
        RAISE EXCEPTION 'La cantidad a reponer debe ser mayor que cero';
    END IF;

    UPDATE ingrediente SET stock_actual = stock_actual + p_cantidad
    WHERE id = p_ingrediente_id
    RETURNING stock_actual, stock_minimo INTO v_stock, v_minimo;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'El ingrediente % no existe', p_ingrediente_id;
    END IF;

    INSERT INTO movimiento_inventario (ingrediente_id, tipo, cantidad, usuario_id)
    VALUES (p_ingrediente_id, 'entrada', p_cantidad, p_usuario_id);

    IF v_stock > v_minimo THEN
        UPDATE alerta_stock SET atendida = TRUE
        WHERE ingrediente_id = p_ingrediente_id AND NOT atendida;
    END IF;
END;
$$;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTO 10: sp_cierre_diario
-- Calcula el cierre de caja de una fecha y lo guarda (o actualiza) en cierre_diario.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE sp_cierre_diario(p_fecha DATE DEFAULT (now() AT TIME ZONE 'America/Guayaquil')::DATE)
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO cierre_diario (fecha, total_pedidos, total_ventas, ticket_promedio,
                               ventas_efectivo, ventas_tarjeta, ventas_transferencia)
    SELECT p_fecha,
           COUNT(*),
           COALESCE(SUM(f.total), 0),
           COALESCE(ROUND(AVG(f.total), 2), 0),
           COALESCE(SUM(f.total) FILTER (WHERE f.forma_pago = 'efectivo'), 0),
           COALESCE(SUM(f.total) FILTER (WHERE f.forma_pago = 'tarjeta'), 0),
           COALESCE(SUM(f.total) FILTER (WHERE f.forma_pago = 'transferencia'), 0)
    FROM factura f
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
