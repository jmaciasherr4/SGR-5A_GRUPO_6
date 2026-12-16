-- ============================================================================
-- 02_disparadores.sql — 10 disparadores (triggers) y sus funciones asociadas
-- Las funciones fnt_* son auxiliares: NO cuentan dentro de las 10 funciones
-- definidas por el usuario del archivo 01_funciones.sql.
-- IMPORTANTE: ejecutar DESPUÉS de cargar 03_datos_historicos.sql y
-- 00_preparacion.sql (los datos históricos se insertan directamente como
-- 'entregado' y los triggers los bloquearían).
-- ============================================================================

-- ----------------------------------------------------------------------------
-- TRIGGER 01: trg_detalle_01_validar  (detalle_pedido, BEFORE INSERT OR UPDATE OR DELETE)
-- Regla: los ítems solo pueden agregarse, modificarse o eliminarse mientras el
-- pedido esté 'pendiente'. En un ítem ya registrado solo puede cambiar la
-- cantidad (no el pedido, el plato ni el precio). En INSERT exige un plato
-- activo y, si no se envía precio_unitario, toma el precio vigente del menú.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_validar_detalle_pedido()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    v_pedido INT;
    v_estado VARCHAR(20);
    v_activo BOOLEAN;
    v_precio NUMERIC(10,2);
BEGIN
    v_pedido := CASE WHEN TG_OP = 'INSERT' THEN NEW.pedido_id ELSE OLD.pedido_id END;

    SELECT estado INTO v_estado FROM pedido WHERE id = v_pedido;
    IF v_estado IS DISTINCT FROM 'pendiente' THEN
        RAISE EXCEPTION 'El pedido % está en estado "%" y no admite cambios en sus ítems', v_pedido, v_estado;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.pedido_id <> OLD.pedido_id OR NEW.plato_id <> OLD.plato_id THEN
            RAISE EXCEPTION 'En un ítem registrado solo se puede modificar la cantidad; elimine el ítem y agregue uno nuevo';
        END IF;
        IF NEW.precio_unitario <> OLD.precio_unitario THEN
            RAISE EXCEPTION 'El precio unitario de un ítem registrado no puede modificarse';
        END IF;
        RETURN NEW;
    END IF;

    -- INSERT
    SELECT activo, precio INTO v_activo, v_precio FROM plato WHERE id = NEW.plato_id;
    IF NOT v_activo THEN
        RAISE EXCEPTION 'El plato % no está disponible en el menú', NEW.plato_id;
    END IF;
    IF NEW.precio_unitario IS NULL THEN
        NEW.precio_unitario := v_precio;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_detalle_01_validar ON detalle_pedido;
CREATE TRIGGER trg_detalle_01_validar
BEFORE INSERT OR UPDATE OR DELETE ON detalle_pedido
FOR EACH ROW EXECUTE FUNCTION fnt_validar_detalle_pedido();

-- ----------------------------------------------------------------------------
-- TRIGGER 02: trg_detalle_02_stock  (detalle_pedido, BEFORE INSERT OR UPDATE OF cantidad)
-- Regla: no se acepta un plato, ni un aumento de su cantidad, si los
-- ingredientes de su receta no alcanzan. Las reducciones de cantidad no se
-- validan porque no consumen más stock.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_validar_stock_detalle()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' OR NEW.cantidad > OLD.cantidad THEN
        IF NOT fn_stock_suficiente(NEW.plato_id, NEW.cantidad) THEN
            RAISE EXCEPTION 'Stock insuficiente de ingredientes para preparar % unidad(es) del plato %', NEW.cantidad, NEW.plato_id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_detalle_02_stock ON detalle_pedido;
CREATE TRIGGER trg_detalle_02_stock
BEFORE INSERT OR UPDATE OF cantidad ON detalle_pedido
FOR EACH ROW EXECUTE FUNCTION fnt_validar_stock_detalle();

-- ----------------------------------------------------------------------------
-- TRIGGER 03: trg_detalle_recalcular_total  (detalle_pedido, AFTER INSERT/UPDATE/DELETE)
-- Mantiene pedido.total sincronizado con la suma de sus ítems.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_recalcular_total_pedido()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        UPDATE pedido SET total = fn_subtotal_pedido(NEW.pedido_id) WHERE id = NEW.pedido_id;
    END IF;
    IF TG_OP = 'DELETE' OR (TG_OP = 'UPDATE' AND OLD.pedido_id <> NEW.pedido_id) THEN
        UPDATE pedido SET total = fn_subtotal_pedido(OLD.pedido_id) WHERE id = OLD.pedido_id;
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_detalle_recalcular_total
AFTER INSERT OR UPDATE OR DELETE ON detalle_pedido
FOR EACH ROW EXECUTE FUNCTION fnt_recalcular_total_pedido();

-- ----------------------------------------------------------------------------
-- TRIGGER 04: trg_pedido_validar_estado  (pedido, BEFORE UPDATE OF estado)
-- Regla de flujo: pendiente → en_preparacion → listo → entregado.
-- 'cancelado' solo desde pendiente o en_preparacion. Un pedido sin ítems
-- no puede pasar a preparación.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_validar_transicion_estado()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.estado = OLD.estado THEN
        RETURN NEW;
    END IF;

    IF NOT (
        (OLD.estado = 'pendiente'      AND NEW.estado IN ('en_preparacion', 'cancelado')) OR
        (OLD.estado = 'en_preparacion' AND NEW.estado IN ('listo', 'cancelado')) OR
        (OLD.estado = 'listo'          AND NEW.estado = 'entregado')
    ) THEN
        RAISE EXCEPTION 'Transición de estado no permitida: % → %', OLD.estado, NEW.estado;
    END IF;

    IF NEW.estado = 'en_preparacion'
       AND NOT EXISTS (SELECT 1 FROM detalle_pedido WHERE pedido_id = NEW.id) THEN
        RAISE EXCEPTION 'El pedido % no tiene ítems y no puede enviarse a cocina', NEW.id;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_pedido_validar_estado
BEFORE UPDATE OF estado ON pedido
FOR EACH ROW EXECUTE FUNCTION fnt_validar_transicion_estado();

-- ----------------------------------------------------------------------------
-- TRIGGER 05: trg_pedido_historial  (pedido, AFTER INSERT OR UPDATE OF estado)
-- Registra cada estado del pedido en historial_estado_pedido.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_registrar_historial_estado()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' OR NEW.estado IS DISTINCT FROM OLD.estado THEN
        INSERT INTO historial_estado_pedido (pedido_id, estado, usuario_id)
        VALUES (NEW.id, NEW.estado, NEW.usuario_id);
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_pedido_historial
AFTER INSERT OR UPDATE OF estado ON pedido
FOR EACH ROW EXECUTE FUNCTION fnt_registrar_historial_estado();

-- ----------------------------------------------------------------------------
-- TRIGGER 06: trg_pedido_ocupar_mesa  (pedido, AFTER INSERT)
-- Al abrir un pedido en mesa, la mesa pasa a 'ocupada'.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_ocupar_mesa_pedido()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mesa SET estado = 'ocupada' WHERE id = NEW.mesa_id;
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_pedido_ocupar_mesa
AFTER INSERT ON pedido
FOR EACH ROW
WHEN (NEW.tipo = 'mesa' AND NEW.mesa_id IS NOT NULL)
EXECUTE FUNCTION fnt_ocupar_mesa_pedido();

-- ----------------------------------------------------------------------------
-- TRIGGER 07: trg_factura_validar  (factura, BEFORE INSERT)
-- Regla: solo se factura un pedido 'entregado', por su total exacto y por un
-- usuario con rol cajero o administrador.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_validar_factura()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    v_estado VARCHAR(20);
    v_total  NUMERIC(10,2);
    v_rol    VARCHAR(50);
BEGIN
    SELECT estado, total INTO v_estado, v_total FROM pedido WHERE id = NEW.pedido_id;
    IF v_estado <> 'entregado' THEN
        RAISE EXCEPTION 'Solo se puede facturar un pedido entregado (estado actual: %)', v_estado;
    END IF;
    IF NEW.total <> v_total THEN
        RAISE EXCEPTION 'El total de la factura (%) no coincide con el total del pedido (%)', NEW.total, v_total;
    END IF;

    SELECT r.nombre INTO v_rol FROM usuario u JOIN rol r ON r.id = u.rol_id WHERE u.id = NEW.usuario_id;
    IF v_rol NOT IN ('cajero', 'administrador') THEN
        RAISE EXCEPTION 'El usuario % (rol %) no tiene permiso para facturar', NEW.usuario_id, v_rol;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_factura_validar
BEFORE INSERT ON factura
FOR EACH ROW EXECUTE FUNCTION fnt_validar_factura();

-- ----------------------------------------------------------------------------
-- TRIGGER 08: trg_factura_liberar_mesa  (factura, AFTER INSERT)
-- Al facturar, la mesa vuelve a 'libre' si no tiene otros pedidos abiertos.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_liberar_mesa_factura()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    v_mesa INT;
BEGIN
    SELECT mesa_id INTO v_mesa FROM pedido WHERE id = NEW.pedido_id;
    IF v_mesa IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM pedido
        WHERE mesa_id = v_mesa
          AND id <> NEW.pedido_id
          AND estado IN ('pendiente', 'en_preparacion', 'listo')
    ) THEN
        UPDATE mesa SET estado = 'libre' WHERE id = v_mesa;
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_factura_liberar_mesa
AFTER INSERT ON factura
FOR EACH ROW EXECUTE FUNCTION fnt_liberar_mesa_factura();

-- ----------------------------------------------------------------------------
-- TRIGGER 09: trg_pedido_descontar_inventario
--             (pedido, AFTER UPDATE OF estado, solo pendiente → en_preparacion)
-- Al enviar a cocina descuenta los ingredientes de las recetas y registra
-- un movimiento de inventario de tipo 'salida' por cada ingrediente.
-- Si algún ingrediente no tiene stock suficiente, RECHAZA la operación completa
-- (el pedido sigue 'pendiente' y no se registra ningún movimiento).
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_descontar_inventario()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    r        RECORD;
    v_nombre VARCHAR(100);
    v_stock  NUMERIC;
BEGIN
    FOR r IN
        SELECT pi.ingrediente_id, SUM(d.cantidad * pi.cantidad_por_plato) AS consumo
        FROM detalle_pedido d
        JOIN plato_ingrediente pi ON pi.plato_id = d.plato_id
        WHERE d.pedido_id = NEW.id
        GROUP BY pi.ingrediente_id
    LOOP
        SELECT i.nombre, i.stock_actual INTO v_nombre, v_stock
        FROM ingrediente i WHERE i.id = r.ingrediente_id
        FOR UPDATE;

        IF v_stock < r.consumo THEN
            RAISE EXCEPTION 'Stock insuficiente de "%" para enviar el pedido % a cocina (requerido: %, disponible: %)',
                v_nombre, NEW.id, r.consumo, v_stock;
        END IF;

        INSERT INTO movimiento_inventario (ingrediente_id, tipo, cantidad, usuario_id)
        VALUES (r.ingrediente_id, 'salida', r.consumo, NEW.usuario_id);

        UPDATE ingrediente
        SET stock_actual = stock_actual - r.consumo
        WHERE id = r.ingrediente_id;
    END LOOP;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_pedido_descontar_inventario ON pedido;
CREATE TRIGGER trg_pedido_descontar_inventario
AFTER UPDATE OF estado ON pedido
FOR EACH ROW
WHEN (OLD.estado = 'pendiente' AND NEW.estado = 'en_preparacion')
EXECUTE FUNCTION fnt_descontar_inventario();

-- ----------------------------------------------------------------------------
-- TRIGGER 10: trg_ingrediente_alerta_stock
--             (ingrediente, AFTER UPDATE OF stock_actual)
-- Genera una alerta cuando el stock baja hasta el mínimo (una alerta pendiente
-- por ingrediente).
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fnt_alerta_stock_minimo()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM alerta_stock WHERE ingrediente_id = NEW.id AND NOT atendida
    ) THEN
        INSERT INTO alerta_stock (ingrediente_id, stock_actual, stock_minimo)
        VALUES (NEW.id, NEW.stock_actual, NEW.stock_minimo);
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_ingrediente_alerta_stock
AFTER UPDATE OF stock_actual ON ingrediente
FOR EACH ROW
WHEN (NEW.stock_actual <= NEW.stock_minimo AND NEW.stock_actual < OLD.stock_actual)
EXECUTE FUNCTION fnt_alerta_stock_minimo();
