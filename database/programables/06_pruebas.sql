-- ============================================================================
-- 06_pruebas.sql — Código de prueba de los 50 elementos (para copiar al informe)
-- Ejecutar bloque por bloque en el Editor SQL de Supabase y capturar cada resultado.
-- Orden: funciones → vistas → triggers → cursores → procedimientos.
-- Las líneas marcadas "-- ESPERADO: ERROR" deben fallar a propósito (evidencia
-- de que la regla de negocio funciona).
-- ============================================================================

-- ############################ FUNCIONES ####################################
-- F01
SELECT id AS pedido, fn_subtotal_pedido(id) AS subtotal FROM pedido WHERE id IN (1, 2, 3);
-- F02
SELECT fn_calcular_iva(100) AS iva_15, fn_calcular_iva(100, 12) AS iva_12;
-- F03
SELECT * FROM fn_desglose_pedido(1);
-- F04
SELECT fn_mesa_disponible(7) AS mesa7_hoy,
       fn_mesa_disponible(2) AS mesa2_ocupada,
       fn_mesa_disponible(9, CURRENT_DATE + 2, '19:00') AS mesa9_con_reserva,
       fn_mesa_disponible(9, CURRENT_DATE + 2, '12:00') AS mesa9_otra_hora;
-- F05
SELECT id AS pedido, fn_tiempo_preparacion(id) AS tiempo_cocina FROM pedido WHERE id IN (1, 2, 3);
-- F06
SELECT fn_stock_suficiente(2, 10) AS ceviche_x10, fn_stock_suficiente(2, 1000) AS ceviche_x1000;
-- F07
SELECT fn_ventas_por_fecha(CURRENT_DATE - 1) AS ventas_ayer;
-- F08
SELECT * FROM fn_platos_mas_vendidos(CURRENT_DATE - 42, CURRENT_DATE, 5);
-- F09
SELECT id AS cliente, fn_clasificar_cliente(id) AS categoria FROM cliente ORDER BY id;
-- F10
SELECT id, nombre, stock_actual, stock_minimo, fn_nivel_stock(id) AS nivel FROM ingrediente ORDER BY id;

-- ############################## VISTAS #####################################
-- V01
SELECT * FROM vw_pedidos_cocina;
-- V02
SELECT * FROM vw_ventas_diarias LIMIT 10;
-- V03
SELECT * FROM vw_ventas_forma_pago;
-- V04
SELECT * FROM vw_ranking_platos LIMIT 10;
-- V05
SELECT * FROM vw_estado_mesas;
-- V06
SELECT * FROM vw_facturacion_detallada ORDER BY emitida_local DESC LIMIT 10;
-- V07
SELECT * FROM vw_stock_critico;
-- V08
SELECT * FROM vw_ventas_por_categoria;
-- V09
SELECT * FROM vw_ventas_por_hora;
-- V10
SELECT * FROM vw_reservas_cliente;

-- ############################# DISPARADORES ################################
-- Cada prueba es independiente: crea su propio pedido de prueba y lo localiza
-- con (SELECT MAX(id) FROM pedido), que es el último pedido creado.

-- T01
INSERT INTO pedido (mesa_id, usuario_id, tipo, num_comensales) VALUES (4, 2, 'mesa', 2);
-- Ítem sin precio: el trigger toma el precio vigente del menú
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 7, 2);
SELECT * FROM detalle_pedido WHERE pedido_id = (SELECT MAX(id) FROM pedido);
-- Plato inactivo → ERROR
UPDATE plato SET activo = FALSE WHERE id = 15;
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 15, 1);   -- ESPERADO: ERROR
UPDATE plato SET activo = TRUE WHERE id = 15;
-- UPDATE: en un ítem registrado no se puede cambiar el precio ni el plato → ERROR
UPDATE detalle_pedido SET precio_unitario = 0.50 WHERE pedido_id = (SELECT MAX(id) FROM pedido);   -- ESPERADO: ERROR
UPDATE detalle_pedido SET plato_id = 1 WHERE pedido_id = (SELECT MAX(id) FROM pedido);             -- ESPERADO: ERROR
-- Pedido entregado: no se puede modificar ni eliminar ningún ítem → ERROR
INSERT INTO pedido (usuario_id, tipo, num_comensales) VALUES (2, 'llevar', 1);
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 1, 2);
UPDATE pedido SET estado = 'en_preparacion' WHERE id = (SELECT MAX(id) FROM pedido);
UPDATE pedido SET estado = 'listo'          WHERE id = (SELECT MAX(id) FROM pedido);
UPDATE pedido SET estado = 'entregado'      WHERE id = (SELECT MAX(id) FROM pedido);
UPDATE detalle_pedido SET cantidad = 99 WHERE pedido_id = (SELECT MAX(id) FROM pedido);            -- ESPERADO: ERROR
DELETE FROM detalle_pedido WHERE pedido_id = (SELECT MAX(id) FROM pedido);                         -- ESPERADO: ERROR
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 3, 1);   -- ESPERADO: ERROR
SELECT * FROM detalle_pedido WHERE pedido_id = (SELECT MAX(id) FROM pedido);                       -- sin cambios (cantidad 2)

-- T02
INSERT INTO pedido (usuario_id, tipo, num_comensales) VALUES (2, 'llevar', 1);
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 7, 1);
-- INSERT con stock insuficiente → ERROR
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 7, 500);   -- ESPERADO: ERROR
-- UPDATE que aumenta la cantidad por encima del stock → ERROR
UPDATE detalle_pedido SET cantidad = 500 WHERE pedido_id = (SELECT MAX(id) FROM pedido) AND plato_id = 7;   -- ESPERADO: ERROR
-- UPDATE razonable → permitido
UPDATE detalle_pedido SET cantidad = 2 WHERE pedido_id = (SELECT MAX(id) FROM pedido) AND plato_id = 7;
SELECT * FROM detalle_pedido WHERE pedido_id = (SELECT MAX(id) FROM pedido);
SELECT id, nombre, stock_actual FROM ingrediente WHERE id = 3;     -- stock real de la carne

-- T03
INSERT INTO pedido (usuario_id, tipo, num_comensales) VALUES (2, 'llevar', 1);
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 7, 2);
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 11, 1);
SELECT id, total FROM pedido WHERE id = (SELECT MAX(id) FROM pedido);          -- 17.00 (INSERT)
UPDATE detalle_pedido SET cantidad = 2 WHERE pedido_id = (SELECT MAX(id) FROM pedido) AND plato_id = 11;
SELECT id, total FROM pedido WHERE id = (SELECT MAX(id) FROM pedido);          -- 19.00 (UPDATE)
DELETE FROM detalle_pedido WHERE pedido_id = (SELECT MAX(id) FROM pedido) AND plato_id = 11;
SELECT id, total FROM pedido WHERE id = (SELECT MAX(id) FROM pedido);          -- 15.00 (DELETE)

-- T04
UPDATE pedido SET estado = 'listo' WHERE id = (SELECT MAX(id) FROM pedido);       -- ESPERADO: ERROR (pendiente → listo)
INSERT INTO pedido (usuario_id, tipo, num_comensales) VALUES (2, 'llevar', 1);
UPDATE pedido SET estado = 'en_preparacion' WHERE id = (SELECT MAX(id) FROM pedido);   -- ESPERADO: ERROR (sin ítems)

-- T05
INSERT INTO pedido (usuario_id, tipo, num_comensales) VALUES (2, 'llevar', 1);
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 1, 2);
UPDATE pedido SET estado = 'en_preparacion' WHERE id = (SELECT MAX(id) FROM pedido);
UPDATE pedido SET estado = 'listo'          WHERE id = (SELECT MAX(id) FROM pedido);
UPDATE pedido SET estado = 'entregado'      WHERE id = (SELECT MAX(id) FROM pedido);
SELECT * FROM historial_estado_pedido WHERE pedido_id = (SELECT MAX(id) FROM pedido) ORDER BY id;

-- T06
SELECT id, numero, estado FROM mesa WHERE id = 6;                      -- ANTES: libre
INSERT INTO pedido (mesa_id, usuario_id, tipo, num_comensales) VALUES (6, 2, 'mesa', 2);
SELECT id, numero, estado FROM mesa WHERE id = 6;                      -- DESPUÉS: ocupada

-- T07
INSERT INTO pedido (usuario_id, tipo, num_comensales) VALUES (2, 'llevar', 1);
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 8, 1);
-- Pedido aún no entregado → ERROR
INSERT INTO factura (pedido_id, usuario_id, total, forma_pago)
VALUES ((SELECT MAX(id) FROM pedido), 3, 4.00, 'efectivo');                       -- ESPERADO: ERROR
UPDATE pedido SET estado = 'en_preparacion' WHERE id = (SELECT MAX(id) FROM pedido);
UPDATE pedido SET estado = 'listo'          WHERE id = (SELECT MAX(id) FROM pedido);
UPDATE pedido SET estado = 'entregado'      WHERE id = (SELECT MAX(id) FROM pedido);
-- Total incorrecto → ERROR
INSERT INTO factura (pedido_id, usuario_id, total, forma_pago)
VALUES ((SELECT MAX(id) FROM pedido), 3, 99.00, 'efectivo');                      -- ESPERADO: ERROR
-- Usuario sin permiso (mesero) → ERROR
INSERT INTO factura (pedido_id, usuario_id, total, forma_pago)
VALUES ((SELECT MAX(id) FROM pedido), 2, 4.00, 'efectivo');                       -- ESPERADO: ERROR
-- Factura correcta por el cajero
INSERT INTO factura (pedido_id, usuario_id, total, forma_pago)
VALUES ((SELECT MAX(id) FROM pedido), 3, 4.00, 'efectivo');
SELECT * FROM factura ORDER BY id DESC LIMIT 1;

-- T08
INSERT INTO pedido (mesa_id, usuario_id, tipo, num_comensales) VALUES (7, 2, 'mesa', 2);
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 8, 1);
UPDATE pedido SET estado = 'en_preparacion' WHERE id = (SELECT MAX(id) FROM pedido);
UPDATE pedido SET estado = 'listo'          WHERE id = (SELECT MAX(id) FROM pedido);
UPDATE pedido SET estado = 'entregado'      WHERE id = (SELECT MAX(id) FROM pedido);
SELECT id, numero, estado FROM mesa WHERE id = 7;                      -- ANTES: ocupada
INSERT INTO factura (pedido_id, usuario_id, total, forma_pago)
VALUES ((SELECT MAX(id) FROM pedido), 3, 4.00, 'tarjeta');
SELECT id, numero, estado FROM mesa WHERE id = 7;                      -- DESPUÉS: libre

-- T09
INSERT INTO pedido (usuario_id, tipo, num_comensales) VALUES (2, 'llevar', 2);
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 7, 2);
SELECT id, nombre, stock_actual FROM ingrediente WHERE id IN (3, 5);   -- ANTES
UPDATE pedido SET estado = 'en_preparacion' WHERE id = (SELECT MAX(id) FROM pedido);
SELECT id, nombre, stock_actual FROM ingrediente WHERE id IN (3, 5);   -- DESPUÉS
SELECT * FROM movimiento_inventario ORDER BY id DESC LIMIT 2;
-- Rechazo por stock insuficiente: el pedido NO pasa a cocina y no se registra nada
INSERT INTO pedido (usuario_id, tipo, num_comensales) VALUES (2, 'llevar', 2);
INSERT INTO detalle_pedido (pedido_id, plato_id, cantidad) VALUES ((SELECT MAX(id) FROM pedido), 7, 2);
UPDATE ingrediente SET stock_actual = 0.20 WHERE id = 3;               -- se simula que casi no queda carne
UPDATE pedido SET estado = 'en_preparacion' WHERE id = (SELECT MAX(id) FROM pedido);   -- ESPERADO: ERROR
SELECT id, estado FROM pedido WHERE id = (SELECT MAX(id) FROM pedido);                -- sigue pendiente
SELECT id, nombre, stock_actual FROM ingrediente WHERE id = 3;                        -- 0.20, sin cambios
SELECT * FROM movimiento_inventario ORDER BY id DESC LIMIT 1;                         -- sin movimiento nuevo
UPDATE ingrediente SET stock_actual = 5.00 WHERE id = 3;               -- se restablece la existencia

-- T10
SELECT id, nombre, stock_actual, stock_minimo FROM ingrediente WHERE id = 6;     -- ANTES
UPDATE ingrediente SET stock_actual = stock_actual - 2 WHERE id = 6;
SELECT id, nombre, stock_actual, stock_minimo FROM ingrediente WHERE id = 6;     -- DESPUÉS (≤ mínimo)
SELECT * FROM alerta_stock ORDER BY id;

-- ############################### CURSORES ##################################
-- C01
SELECT * FROM cur_pedidos_demorados(20);
-- C02
SELECT * FROM cur_ventas_acumuladas_dia(CURRENT_DATE - 1);
-- C03
SELECT * FROM cur_ingredientes_criticos();
-- C04
SELECT * FROM cur_clasificar_clientes();
-- C05
SELECT * FROM cur_proyeccion_stock(14);
-- C06
SELECT * FROM cur_promedio_ventas_dia_semana();
-- C07
SELECT * FROM cur_platos_baja_rotacion(7, 25);
-- C08
SELECT * FROM cur_uso_mesas(CURRENT_DATE - 42, CURRENT_DATE);
-- C09
SELECT * FROM cur_pedidos_sin_factura();
-- C10 (modifica datos: capturar antes y después)
SELECT id, cliente_id, fecha, estado, asistio FROM reserva WHERE estado = 'activa' ORDER BY fecha;
SELECT * FROM cur_cerrar_reservas_vencidas();
SELECT id, cliente_id, fecha, estado, asistio FROM reserva ORDER BY fecha LIMIT 20;

-- ######################## PROCEDIMIENTOS ALMACENADOS #######################
-- Nota: CALL no admite subconsultas como argumento, por eso se usan bloques DO
-- para tomar el id más reciente (el que acaba de crearse).

-- P01
CALL sp_registrar_cliente('Rosa', 'Quimí', '0955512345', '0990001111');
SELECT c.id, p.nombres, p.apellidos, p.documento FROM cliente c JOIN persona p ON p.id = c.persona_id ORDER BY c.id DESC LIMIT 2;
CALL sp_registrar_cliente('Rosa', 'Quimí', '0955512345');            -- ESPERADO: ERROR (documento duplicado)
CALL sp_registrar_cliente('Pepe', 'Mora', '123');                    -- ESPERADO: ERROR (documento inválido)

-- P02
DO $$ DECLARE v_cli INT := (SELECT MAX(id) FROM cliente);
BEGIN CALL sp_crear_reserva(v_cli, 10, CURRENT_DATE + 1, '20:00', 4); END $$;
SELECT * FROM reserva ORDER BY id DESC LIMIT 1;
DO $$ DECLARE v_cli INT := (SELECT MAX(id) FROM cliente);
BEGIN CALL sp_crear_reserva(v_cli, 10, CURRENT_DATE + 1, '21:00', 4); END $$;   -- ESPERADO: ERROR (mesa no disponible)
DO $$ DECLARE v_cli INT := (SELECT MAX(id) FROM cliente);
BEGIN CALL sp_crear_reserva(v_cli, 10, CURRENT_DATE + 1, '15:00', 9); END $$;   -- ESPERADO: ERROR (capacidad)

-- P03
DO $$ DECLARE v_res INT := (SELECT MAX(id) FROM reserva);
BEGIN CALL sp_registrar_asistencia(v_res, TRUE); END $$;
SELECT id, estado, asistio FROM reserva ORDER BY id DESC LIMIT 1;
DO $$ DECLARE v_res INT := (SELECT MAX(id) FROM reserva);
BEGIN CALL sp_registrar_asistencia(v_res, TRUE); END $$;                         -- ESPERADO: ERROR (ya cerrada)

-- P04
CALL sp_abrir_pedido(2, 'mesa', 8, 3);
SELECT id, mesa_id, tipo, estado, total FROM pedido ORDER BY id DESC LIMIT 1;
SELECT id, numero, estado FROM mesa WHERE id = 8;
CALL sp_abrir_pedido(3, 'mesa', 9, 2);                               -- ESPERADO: ERROR (un cajero no abre pedidos)

-- P05
DO $$ DECLARE v_ped INT := (SELECT MAX(id) FROM pedido);
BEGIN
    CALL sp_agregar_item_pedido(v_ped, 5, 2);
    CALL sp_agregar_item_pedido(v_ped, 5, 1);      -- suma a la línea existente
    CALL sp_agregar_item_pedido(v_ped, 10, 2);
END $$;
SELECT * FROM detalle_pedido WHERE pedido_id = (SELECT MAX(id) FROM pedido);
SELECT id, total FROM pedido WHERE id = (SELECT MAX(id) FROM pedido);

-- P06
DO $$ DECLARE v_ped INT := (SELECT MAX(id) FROM pedido);
BEGIN
    CALL sp_avanzar_estado_pedido(v_ped);          -- en_preparacion
    CALL sp_avanzar_estado_pedido(v_ped);          -- listo
    CALL sp_avanzar_estado_pedido(v_ped);          -- entregado
END $$;
SELECT * FROM historial_estado_pedido WHERE pedido_id = (SELECT MAX(id) FROM pedido) ORDER BY id;
DO $$ DECLARE v_ped INT := (SELECT MAX(id) FROM pedido);
BEGIN CALL sp_avanzar_estado_pedido(v_ped); END $$;                              -- ESPERADO: ERROR

-- P07 (cancelar un pedido que ya estaba en cocina devuelve el inventario)
CALL sp_abrir_pedido(2, 'mesa', 9, 2);
DO $$ DECLARE v_ped INT := (SELECT MAX(id) FROM pedido);
BEGIN
    CALL sp_agregar_item_pedido(v_ped, 7, 2);
    CALL sp_avanzar_estado_pedido(v_ped);          -- pasa a cocina y descuenta inventario
END $$;
SELECT id, nombre, stock_actual FROM ingrediente WHERE id = 3;        -- ANTES de cancelar
DO $$ DECLARE v_ped INT := (SELECT MAX(id) FROM pedido);
BEGIN CALL sp_cancelar_pedido(v_ped, 2); END $$;
SELECT id, nombre, stock_actual FROM ingrediente WHERE id = 3;        -- DESPUÉS (recuperado)
SELECT id, estado FROM pedido WHERE id = (SELECT MAX(id) FROM pedido);
SELECT id, numero, estado FROM mesa WHERE id = 9;
SELECT * FROM movimiento_inventario ORDER BY id DESC LIMIT 2;

-- P08
DO $$ DECLARE v_ped INT := (SELECT MAX(id) FROM pedido WHERE mesa_id = 8);
BEGIN CALL sp_generar_factura(v_ped, 3, 'tarjeta'); END $$;
SELECT * FROM factura ORDER BY id DESC LIMIT 1;
DO $$ DECLARE v_ped INT := (SELECT MAX(id) FROM pedido WHERE mesa_id = 8);
BEGIN CALL sp_generar_factura(v_ped, 3, 'tarjeta'); END $$;                      -- ESPERADO: ERROR (ya facturado)
SELECT id, numero, estado FROM mesa WHERE id = 8;                     -- libre (trigger)

-- P09
SELECT id, nombre, stock_actual, stock_minimo FROM ingrediente WHERE id = 3;
SELECT * FROM alerta_stock;
CALL sp_reponer_ingrediente(3, 20, 1);
SELECT id, nombre, stock_actual, stock_minimo FROM ingrediente WHERE id = 3;
SELECT * FROM alerta_stock;                                           -- atendida = true
CALL sp_reponer_ingrediente(3, -5, 1);                                -- ESPERADO: ERROR

-- P10
CALL sp_cierre_diario();
CALL sp_cierre_diario(CURRENT_DATE - 1);
SELECT * FROM cierre_diario ORDER BY fecha DESC;
