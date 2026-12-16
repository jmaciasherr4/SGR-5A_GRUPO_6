-- ============================================================================
-- 07_correcciones.sql — Correcciones del docente sobre 3 disparadores
--   * trg_detalle_01_validar : ahora valida INSERT, UPDATE y DELETE
--   * trg_detalle_02_stock   : ahora valida INSERT y aumentos de cantidad (UPDATE)
--   * trg_pedido_descontar_inventario : rechaza la operación si falta stock
--                                       (ya no usa GREATEST)
-- Es idempotente: se puede ejecutar varias veces. Requiere haber ejecutado
-- antes 00_preparacion.sql y 01 a 05.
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
