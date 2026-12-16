"""
Capa de acceso a elementos programables de PostgreSQL (procedimientos, funciones,
cursores y vistas). Usa exclusivamente consultas parametrizadas (%s) y nombres
validados contra listas blancas definidas en código.
"""

import logging
import re
from typing import Any

from django.db import DatabaseError, connection, transaction

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------------------
# Constantes con nombres exactos de elementos programables en PostgreSQL
# ----------------------------------------------------------------------------

# Procedimientos almacenados (CALL)
SP_REGISTRAR_CLIENTE = 'sp_registrar_cliente'
SP_CREAR_RESERVA = 'sp_crear_reserva'
SP_REGISTRAR_ASISTENCIA = 'sp_registrar_asistencia'
SP_ABRIR_PEDIDO = 'sp_abrir_pedido'
SP_AGREGAR_ITEM_PEDIDO = 'sp_agregar_item_pedido'
SP_AVANZAR_ESTADO_PEDIDO = 'sp_avanzar_estado_pedido'
SP_CANCELAR_PEDIDO = 'sp_cancelar_pedido'
SP_GENERAR_FACTURA = 'sp_generar_factura'
SP_REPONER_INGREDIENTE = 'sp_reponer_ingrediente'
SP_CIERRE_DIARIO = 'sp_cierre_diario'

PROCEDIMIENTOS_PERMITIDOS = frozenset({
    SP_REGISTRAR_CLIENTE,
    SP_CREAR_RESERVA,
    SP_REGISTRAR_ASISTENCIA,
    SP_ABRIR_PEDIDO,
    SP_AGREGAR_ITEM_PEDIDO,
    SP_AVANZAR_ESTADO_PEDIDO,
    SP_CANCELAR_PEDIDO,
    SP_GENERAR_FACTURA,
    SP_REPONER_INGREDIENTE,
    SP_CIERRE_DIARIO,
})

# Funciones escalares y de tabla (fn_* y cur_*)
FN_SUBTOTAL_PEDIDO = 'fn_subtotal_pedido'
FN_CALCULAR_IVA = 'fn_calcular_iva'
FN_DESGLOSE_PEDIDO = 'fn_desglose_pedido'
FN_MESA_DISPONIBLE = 'fn_mesa_disponible'
FN_NIVEL_STOCK = 'fn_nivel_stock'
FN_PLATOS_MAS_VENDIDOS = 'fn_platos_mas_vendidos'
FN_STOCK_SUFICIENTE = 'fn_stock_suficiente'
FN_CLASIFICAR_CLIENTE = 'fn_clasificar_cliente'
FN_TIEMPO_PREPARACION = 'fn_tiempo_preparacion'
FN_VENTAS_POR_FECHA = 'fn_ventas_por_fecha'

CUR_PEDIDOS_DEMORADOS = 'cur_pedidos_demorados'
CUR_VENTAS_ACUMULADAS_DIA = 'cur_ventas_acumuladas_dia'
CUR_INGREDIENTES_CRITICOS = 'cur_ingredientes_criticos'
CUR_CLASIFICAR_CLIENTES = 'cur_clasificar_clientes'
CUR_PLATOS_BAJA_ROTACION = 'cur_platos_baja_rotacion'
CUR_PEDIDOS_SIN_FACTURA = 'cur_pedidos_sin_factura'
CUR_USO_MESAS = 'cur_uso_mesas'
CUR_PROYECCION_STOCK = 'cur_proyeccion_stock'
CUR_CERRAR_RESERVAS_VENCIDAS = 'cur_cerrar_reservas_vencidas'
CUR_PROMEDIO_VENTAS_DIA_SEMANA = 'cur_promedio_ventas_dia_semana'

FUNCIONES_PERMITIDAS = frozenset({
    FN_SUBTOTAL_PEDIDO,
    FN_CALCULAR_IVA,
    FN_DESGLOSE_PEDIDO,
    FN_MESA_DISPONIBLE,
    FN_NIVEL_STOCK,
    FN_PLATOS_MAS_VENDIDOS,
    FN_STOCK_SUFICIENTE,
    FN_CLASIFICAR_CLIENTE,
    FN_TIEMPO_PREPARACION,
    FN_VENTAS_POR_FECHA,
    CUR_PEDIDOS_DEMORADOS,
    CUR_VENTAS_ACUMULADAS_DIA,
    CUR_INGREDIENTES_CRITICOS,
    CUR_CLASIFICAR_CLIENTES,
    CUR_PLATOS_BAJA_ROTACION,
    CUR_PEDIDOS_SIN_FACTURA,
    CUR_USO_MESAS,
    CUR_PROYECCION_STOCK,
    CUR_CERRAR_RESERVAS_VENCIDAS,
    CUR_PROMEDIO_VENTAS_DIA_SEMANA,
})

# Vistas (vw_*)
VW_PEDIDOS_COCINA = 'vw_pedidos_cocina'
VW_ESTADO_MESAS = 'vw_estado_mesas'
VW_VENTAS_DIARIAS = 'vw_ventas_diarias'
VW_VENTAS_FORMA_PAGO = 'vw_ventas_forma_pago'
VW_RANKING_PLATOS = 'vw_ranking_platos'
VW_STOCK_CRITICO = 'vw_stock_critico'
VW_RESERVAS_CLIENTE = 'vw_reservas_cliente'
VW_VENTAS_POR_CATEGORIA = 'vw_ventas_por_categoria'
VW_VENTAS_POR_HORA = 'vw_ventas_por_hora'
VW_FACTURACION_DETALLADA = 'vw_facturacion_detallada'

VISTAS_PERMITIDAS = frozenset({
    VW_PEDIDOS_COCINA,
    VW_ESTADO_MESAS,
    VW_VENTAS_DIARIAS,
    VW_VENTAS_FORMA_PAGO,
    VW_RANKING_PLATOS,
    VW_STOCK_CRITICO,
    VW_RESERVAS_CLIENTE,
    VW_VENTAS_POR_CATEGORIA,
    VW_VENTAS_POR_HORA,
    VW_FACTURACION_DETALLADA,
})

_IDENT_RE = re.compile(r'^[a-z_][a-z0-9_]*$')


def extraer_mensaje_bd(exc: Exception) -> str:
    """
    Extrae el mensaje principal legible generado por RAISE EXCEPTION en PostgreSQL
    usando psycopg 3 (sin CONTEXT ni detalles técnicos internos).
    """
    actual: BaseException | None = exc
    while actual is not None:
        diag = getattr(actual, 'diag', None)
        if diag is not None:
            msg = getattr(diag, 'message_primary', None)
            if msg:
                return str(msg).strip()
        actual = getattr(actual, '__cause__', None)

    logger.error('Error de base de datos no controlado: %s', type(exc).__name__)
    return 'Ocurrió un error al procesar la operación en la base de datos.'


def _placeholders(cantidad: int) -> str:
    return ', '.join(['%s'] * cantidad)


def _filas_como_diccionarios(cursor) -> list[dict[str, Any]]:
    if cursor.description is None:
        return []
    columnas = [col[0] for col in cursor.description]
    return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


def llamar_procedimiento(
    nombre: str,
    params: list[Any] | tuple[Any, ...] = (),
    con_retorno: bool = False,
) -> Any:
    """
    Ejecuta un procedimiento almacenado mediante CALL dentro de una transacción atómica.
    Si el procedimiento tiene parámetro INOUT (como sp_abrir_pedido o sp_registrar_cliente)
    y se pasa None en la posición correspondiente con con_retorno=True, retorna el valor.
    """
    if nombre not in PROCEDIMIENTOS_PERMITIDOS:
        raise ValueError(f'Procedimiento no autorizado: {nombre}')

    parametros = list(params)
    sql = f'CALL {nombre}({_placeholders(len(parametros))})'

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(sql, parametros)
            if con_retorno or cursor.description is not None:
                fila = cursor.fetchone()
                if fila is None:
                    return None
                return fila[0] if len(fila) == 1 else fila
    return None


def llamar_funcion(
    nombre: str,
    params: list[Any] | tuple[Any, ...] = (),
    retorna_tabla: bool = False,
) -> Any:
    """
    Ejecuta una función de PostgreSQL (fn_* o cur_*).
    - retorna_tabla=False: ejecuta SELECT nombre(...) y devuelve un valor escalar.
    - retorna_tabla=True : ejecuta SELECT * FROM nombre(...) y devuelve una lista de dicts.
    """
    if nombre not in FUNCIONES_PERMITIDAS:
        raise ValueError(f'Función no autorizada: {nombre}')

    parametros = list(params)
    placeholders = _placeholders(len(parametros))
    if retorna_tabla:
        sql = f'SELECT * FROM {nombre}({placeholders})'
    else:
        sql = f'SELECT {nombre}({placeholders})'

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(sql, parametros)
            if retorna_tabla:
                return _filas_como_diccionarios(cursor)
            fila = cursor.fetchone()
            return fila[0] if fila else None


def consultar_vista(
    nombre: str,
    filtros: dict[str, Any] | None = None,
    orden: str | None = None,
    limite: int | None = None,
) -> list[dict[str, Any]]:
    """
    Consulta una vista autorizada (vw_*) con filtros parametrizados opcionales.
    Los nombres de columnas y orden se validan estrictamente como identificadores simples.
    """
    if nombre not in VISTAS_PERMITIDAS:
        raise ValueError(f'Vista no autorizada: {nombre}')

    sql = f'SELECT * FROM {nombre}'
    parametros: list[Any] = []

    if filtros:
        clausulas = []
        for columna, valor in filtros.items():
            if not _IDENT_RE.match(columna):
                raise ValueError(f'Nombre de columna inválido: {columna}')
            if valor is None:
                clausulas.append(f'{columna} IS NULL')
            else:
                clausulas.append(f'{columna} = %s')
                parametros.append(valor)
        if clausulas:
            sql += ' WHERE ' + ' AND '.join(clausulas)

    if orden:
        desc = orden.startswith('-')
        col_orden = orden[1:] if desc else orden
        if not _IDENT_RE.match(col_orden):
            raise ValueError(f'Columna de orden inválida: {orden}')
        sql += f' ORDER BY {col_orden} ' + ('DESC' if desc else 'ASC')

    if limite is not None:
        if not isinstance(limite, int) or limite <= 0:
            raise ValueError('El límite debe ser un entero positivo')
        sql += ' LIMIT %s'
        parametros.append(limite)

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(sql, parametros)
            return _filas_como_diccionarios(cursor)
