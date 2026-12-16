"""
Vistas del módulo Reportes y Analítica (Pantalla 13, solo administrador):
- Indicadores generales, ventas, pedidos, inventario y reservas desde PostgreSQL
- Reutiliza fn_ventas_por_fecha, fn_platos_mas_vendidos, fn_tiempo_preparacion,
  cur_promedio_ventas_dia_semana, cur_pedidos_demorados, cur_uso_mesas,
  cur_platos_baja_rotacion, cur_proyeccion_stock y vistas vw_*
- Alimenta gráficos Chart.js exclusivamente con datos reales de PostgreSQL
"""

import logging
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.db import DatabaseError, connection
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone

from nucleo.configuracion import obtener_config
from nucleo.db import (
    CUR_PEDIDOS_DEMORADOS,
    CUR_PLATOS_BAJA_ROTACION,
    CUR_PROMEDIO_VENTAS_DIA_SEMANA,
    CUR_PROYECCION_STOCK,
    CUR_USO_MESAS,
    FN_PLATOS_MAS_VENDIDOS,
    FN_VENTAS_POR_FECHA,
    VW_ESTADO_MESAS,
    VW_PEDIDOS_COCINA,
    VW_RANKING_PLATOS,
    VW_RESERVAS_CLIENTE,
    VW_STOCK_CRITICO,
    VW_VENTAS_DIARIAS,
    VW_VENTAS_FORMA_PAGO,
    VW_VENTAS_POR_CATEGORIA,
    VW_VENTAS_POR_HORA,
    consultar_vista,
    llamar_funcion,
)
from nucleo.decoradores import roles_permitidos

logger = logging.getLogger(__name__)

_ESTADOS_PEDIDO = ('pendiente', 'en_preparacion', 'listo', 'entregado', 'cancelado')
_TIPOS_PEDIDO = ('mesa', 'llevar')
_PERIODOS = {'7d': 6, '30d': 29, '90d': 89}


def _resolver_rango_fechas(request: HttpRequest) -> tuple[date, date, str]:
    hoy = timezone.localdate()
    periodo = (request.GET.get('periodo') or '').strip().lower()
    desde_raw = (request.GET.get('desde') or '').strip()
    hasta_raw = (request.GET.get('hasta') or '').strip()

    if periodo in _PERIODOS and not (desde_raw and hasta_raw and periodo == 'personalizado'):
        dias_atras = _PERIODOS[periodo]
        return hoy - timedelta(days=dias_atras), hoy, periodo

    if desde_raw or hasta_raw:
        try:
            desde = date.fromisoformat(desde_raw) if desde_raw else hoy - timedelta(days=29)
            hasta = date.fromisoformat(hasta_raw) if hasta_raw else hoy
            if desde > hasta:
                messages.warning(request, 'La fecha inicial no puede ser mayor a la final; se aplicaron los últimos 30 días.')
                return hoy - timedelta(days=29), hoy, '30d'
            return desde, hasta, 'personalizado'
        except ValueError:
            messages.warning(request, 'Formato de fecha inválido; se aplicaron los últimos 30 días.')
            return hoy - timedelta(days=29), hoy, '30d'

    return hoy - timedelta(days=29), hoy, '30d'


@roles_permitidos('administrador')
def index(request: HttpRequest) -> HttpResponse:
    """Panel completo de reportes analíticos alimentado desde PostgreSQL."""
    hoy = timezone.localdate()
    desde, hasta, periodo = _resolver_rango_fechas(request)

    estado_filtro = (request.GET.get('estado') or '').strip().lower()
    if estado_filtro not in _ESTADOS_PEDIDO:
        estado_filtro = ''

    tipo_filtro = (request.GET.get('tipo') or '').strip().lower()
    if tipo_filtro not in _TIPOS_PEDIDO:
        tipo_filtro = ''

    config = obtener_config()
    try:
        minutos_alerta = max(1, int(config.get('minutos_alerta_pedido', 20)))
    except (ValueError, TypeError):
        minutos_alerta = 20
    try:
        dias_proyeccion = max(1, int(config.get('dias_proyeccion_stock', 14)))
    except (ValueError, TypeError):
        dias_proyeccion = 14

    # 1. Ventas de hoy y del período usando fn_ventas_por_fecha y vw_ventas_diarias
    ventas_hoy = llamar_funcion(FN_VENTAS_POR_FECHA, [hoy]) or Decimal('0.00')
    todas_ventas_diarias = consultar_vista(VW_VENTAS_DIARIAS)
    ventas_diarias_rango = [
        v for v in todas_ventas_diarias if desde <= v['fecha'] <= hasta
    ]
    ventas_diarias_cron = sorted(ventas_diarias_rango, key=lambda x: x['fecha'])

    ventas_periodo = sum((v['total_ventas'] or Decimal('0.00')) for v in ventas_diarias_rango)
    facturas_periodo = sum(int(v['facturas'] or 0) for v in ventas_diarias_rango)
    ticket_promedio_periodo = (
        (ventas_periodo / facturas_periodo).quantize(Decimal('0.01'))
        if facturas_periodo > 0
        else Decimal('0.00')
    )

    # 2. Vistas y funciones analíticas de PostgreSQL
    promedio_dia_semana = llamar_funcion(CUR_PROMEDIO_VENTAS_DIA_SEMANA, retorna_tabla=True)
    platos_mas_vendidos = llamar_funcion(FN_PLATOS_MAS_VENDIDOS, [desde, hasta, 10], retorna_tabla=True)
    dias_rango = max(1, (hasta - desde).days + 1)
    platos_baja_rotacion = llamar_funcion(CUR_PLATOS_BAJA_ROTACION, [dias_rango, 25], retorna_tabla=True)
    uso_mesas = llamar_funcion(CUR_USO_MESAS, [desde, hasta], retorna_tabla=True)

    ventas_forma_pago = consultar_vista(VW_VENTAS_FORMA_PAGO)
    ventas_categoria = consultar_vista(VW_VENTAS_POR_CATEGORIA)
    ventas_hora = consultar_vista(VW_VENTAS_POR_HORA)
    ranking_platos = consultar_vista(VW_RANKING_PLATOS, limite=10)
    estado_mesas = consultar_vista(VW_ESTADO_MESAS)
    stock_critico = consultar_vista(VW_STOCK_CRITICO)
    proyeccion_stock = llamar_funcion(CUR_PROYECCION_STOCK, [dias_proyeccion], retorna_tabla=True)
    pedidos_cocina = consultar_vista(VW_PEDIDOS_COCINA)
    pedidos_demorados = llamar_funcion(CUR_PEDIDOS_DEMORADOS, [minutos_alerta], retorna_tabla=True)
    reservas_clientes = consultar_vista(VW_RESERVAS_CLIENTE, limite=12)

    mesas_libres = sum(1 for m in estado_mesas if m['estado'] == 'libre')
    mesas_ocupadas = sum(1 for m in estado_mesas if m['estado'] == 'ocupada')
    mesas_reservadas = sum(1 for m in estado_mesas if m['estado'] == 'reservada')

    # 3. Pedidos del período filtrado (estado, tipo y tiempo promedio con fn_tiempo_preparacion)
    filtros_sql = ["(creado_en AT TIME ZONE 'America/Guayaquil')::DATE BETWEEN %s AND %s"]
    params_sql: list = [desde, hasta]
    if estado_filtro:
        filtros_sql.append('estado = %s')
        params_sql.append(estado_filtro)
    if tipo_filtro:
        filtros_sql.append('tipo = %s')
        params_sql.append(tipo_filtro)
    where_pedidos = ' AND '.join(filtros_sql)

    with connection.cursor() as cursor:
        cursor.execute(
            f'''
            SELECT estado, COUNT(*) AS cantidad, COALESCE(SUM(total), 0)::NUMERIC(12,2) AS monto
            FROM pedido
            WHERE {where_pedidos}
            GROUP BY estado
            ORDER BY cantidad DESC;
            ''',
            params_sql,
        )
        pedidos_por_estado = [
            {'estado': r[0], 'cantidad': int(r[1]), 'monto': r[2]}
            for r in cursor.fetchall()
        ]

        cursor.execute(
            f'''
            SELECT tipo, COUNT(*) AS cantidad, COALESCE(SUM(total), 0)::NUMERIC(12,2) AS monto
            FROM pedido
            WHERE {where_pedidos}
            GROUP BY tipo
            ORDER BY cantidad DESC;
            ''',
            params_sql,
        )
        pedidos_por_tipo = [
            {'tipo': r[0], 'cantidad': int(r[1]), 'monto': r[2]}
            for r in cursor.fetchall()
        ]

        cursor.execute(
            f'''
            SELECT ROUND(AVG(EXTRACT(EPOCH FROM fn_tiempo_preparacion(id)) / 60.0), 1)
            FROM pedido
            WHERE {where_pedidos}
              AND fn_tiempo_preparacion(id) IS NOT NULL;
            ''',
            params_sql,
        )
        fila_tiempo = cursor.fetchone()
        tiempo_promedio_min = fila_tiempo[0] if fila_tiempo and fila_tiempo[0] is not None else None

        # Movimientos de inventario reales en el rango de fechas
        cursor.execute(
            '''
            SELECT tipo, COUNT(*) AS movimientos, COALESCE(SUM(cantidad), 0)::NUMERIC(12,2) AS total_cantidad
            FROM movimiento_inventario
            WHERE (fecha AT TIME ZONE 'America/Guayaquil')::DATE BETWEEN %s AND %s
            GROUP BY tipo
            ORDER BY tipo;
            ''',
            [desde, hasta],
        )
        resumen_movimientos = [
            {'tipo': r[0], 'movimientos': int(r[1]), 'total_cantidad': r[2]}
            for r in cursor.fetchall()
        ]

        cursor.execute(
            '''
            SELECT m.fecha AT TIME ZONE 'America/Guayaquil' AS fecha_local,
                   i.nombre AS ingrediente,
                   i.unidad,
                   m.tipo,
                   m.cantidad,
                   u.username
            FROM movimiento_inventario m
            JOIN ingrediente i ON i.id = m.ingrediente_id
            JOIN usuario u ON u.id = m.usuario_id
            WHERE (m.fecha AT TIME ZONE 'America/Guayaquil')::DATE BETWEEN %s AND %s
            ORDER BY m.fecha DESC, m.id DESC
            LIMIT 15;
            ''',
            [desde, hasta],
        )
        movimientos_recientes = [
            {
                'fecha_local': r[0],
                'ingrediente': r[1],
                'unidad': r[2],
                'tipo': r[3],
                'cantidad': r[4],
                'username': r[5],
            }
            for r in cursor.fetchall()
        ]

    total_pedidos_periodo = sum(p['cantidad'] for p in pedidos_por_estado)
    pedidos_entregados_periodo = next((p['cantidad'] for p in pedidos_por_estado if p['estado'] == 'entregado'), 0)
    pedidos_cancelados_periodo = next((p['cantidad'] for p in pedidos_por_estado if p['estado'] == 'cancelado'), 0)

    # 4. Datos reales para gráficos Chart.js (serializados vía json_script)
    etiquetas_estado = {
        'pendiente': 'Pendiente',
        'en_preparacion': 'En preparación',
        'listo': 'Listo',
        'entregado': 'Entregado',
        'cancelado': 'Cancelado',
    }
    graficos_datos = {
        'ventas_fecha': {
            'labels': [v['fecha'].strftime('%d/%m') for v in ventas_diarias_cron],
            'values': [float(v['total_ventas'] or 0) for v in ventas_diarias_cron],
        },
        'ventas_dia_semana': {
            'labels': [d['dia_semana'] for d in promedio_dia_semana],
            'values': [float(d['promedio_ventas'] or 0) for d in promedio_dia_semana],
        },
        'pedidos_estado': {
            'labels': [etiquetas_estado.get(p['estado'], p['estado']) for p in pedidos_por_estado],
            'values': [p['cantidad'] for p in pedidos_por_estado],
        },
        'stock_critico': {
            'labels': [s['ingrediente'] for s in stock_critico],
            'actual': [float(s['stock_actual'] or 0) for s in stock_critico],
            'minimo': [float(s['stock_minimo'] or 0) for s in stock_critico],
        },
    }

    return render(
        request,
        'reportes/index.html',
        {
            'desde': desde,
            'hasta': hasta,
            'periodo': periodo,
            'estado_filtro': estado_filtro,
            'tipo_filtro': tipo_filtro,
            'estados_disponibles': _ESTADOS_PEDIDO,
            'tipos_disponibles': _TIPOS_PEDIDO,
            'indicadores': {
                'ventas_hoy': ventas_hoy,
                'ventas_periodo': ventas_periodo,
                'facturas_periodo': facturas_periodo,
                'ticket_promedio': ticket_promedio_periodo,
                'total_pedidos': total_pedidos_periodo,
                'pedidos_entregados': pedidos_entregados_periodo,
                'pedidos_cancelados': pedidos_cancelados_periodo,
                'mesas_libres': mesas_libres,
                'mesas_ocupadas': mesas_ocupadas,
                'mesas_reservadas': mesas_reservadas,
                'mesas_total': len(estado_mesas),
                'stock_critico_count': len(stock_critico),
                'tiempo_promedio_min': tiempo_promedio_min,
            },
            'promedio_dia_semana': promedio_dia_semana,
            'platos_mas_vendidos': platos_mas_vendidos,
            'platos_baja_rotacion': platos_baja_rotacion,
            'uso_mesas': uso_mesas,
            'ventas_diarias': ventas_diarias_rango[:15],
            'ventas_forma_pago': ventas_forma_pago,
            'ventas_categoria': ventas_categoria,
            'ventas_hora': ventas_hora,
            'ranking_platos': ranking_platos,
            'pedidos_por_estado': pedidos_por_estado,
            'pedidos_por_tipo': pedidos_por_tipo,
            'pedidos_cocina': pedidos_cocina,
            'pedidos_demorados': pedidos_demorados,
            'minutos_alerta': minutos_alerta,
            'stock_critico': stock_critico,
            'proyeccion_stock': proyeccion_stock,
            'dias_proyeccion': dias_proyeccion,
            'resumen_movimientos': resumen_movimientos,
            'movimientos_recientes': movimientos_recientes,
            'reservas_clientes': reservas_clientes,
            'graficos_datos': graficos_datos,
        },
    )
