-- ============================================================================
-- database/cambios/03_desglose_iva_incluido.sql
-- Coherencia del desglose tributario en fn_desglose_pedido:
-- En todo el sistema (plato.precio, pedido.total vía trg_detalle_recalcular_total,
-- trg_factura_validar, cur_pedidos_sin_factura, sp_generar_factura y las
-- facturas históricas), los precios del menú ya incluyen IVA (PVP final).
-- Por ello, fn_desglose_pedido debe desglosar la base imponible y el IVA
-- incluidos dentro del total real del pedido, de modo que subtotal + iva = total.
-- No altera tablas, columnas, triggers, procedimientos ni datos históricos.
-- ============================================================================

CREATE OR REPLACE FUNCTION fn_desglose_pedido(p_pedido_id INT, p_tasa_iva NUMERIC DEFAULT 15)
RETURNS TABLE (subtotal NUMERIC(10,2), iva NUMERIC(10,2), total NUMERIC(10,2))
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_total NUMERIC(10,2);
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pedido WHERE id = p_pedido_id) THEN
        RAISE EXCEPTION 'El pedido % no existe', p_pedido_id;
    END IF;
    IF p_tasa_iva IS NULL OR p_tasa_iva < 0 OR p_tasa_iva > 100 THEN
        RAISE EXCEPTION 'La tasa de IVA debe estar entre 0 y 100';
    END IF;

    v_total  := fn_subtotal_pedido(p_pedido_id);
    total    := v_total;
    subtotal := ROUND(v_total / (1 + (p_tasa_iva / 100)), 2);
    iva      := v_total - subtotal;
    RETURN NEXT;
END;
$$;
