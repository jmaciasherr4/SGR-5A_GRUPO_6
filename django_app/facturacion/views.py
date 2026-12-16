"""
Vistas del módulo Facturación (Pantalla 11):
- Pedidos entregados sin facturar mediante cur_pedidos_sin_factura()
- Desglose con fn_desglose_pedido(pedido_id, iva_configurado)
- Emisión de factura con CALL sp_generar_factura(pedido_id, cajero_id, forma_pago)
- Historial de facturas con vw_facturacion_detallada (emitida_local ya en hora Guayaquil)
"""

import logging
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from nucleo.configuracion import obtener_config
from nucleo.db import (
    CUR_PEDIDOS_SIN_FACTURA,
    FN_DESGLOSE_PEDIDO,
    FN_VENTAS_POR_FECHA,
    SP_GENERAR_FACTURA,
    VW_FACTURACION_DETALLADA,
    consultar_vista,
    extraer_mensaje_bd,
    llamar_funcion,
    llamar_procedimiento,
)
from nucleo.decoradores import roles_permitidos
from nucleo.models import DetallePedido, Factura, Pedido

logger = logging.getLogger(__name__)

FORMAS_PAGO = [
    ('efectivo', 'Efectivo'),
    ('tarjeta', 'Tarjeta'),
    ('transferencia', 'Transferencia'),
]
_FORMAS_VALIDAS = {k for k, _ in FORMAS_PAGO}


def _obtener_iva_config() -> Decimal:
    config = obtener_config()
    try:
        iva = Decimal(str(config.get('iva_porcentaje', '15')))
        if Decimal('0') <= iva <= Decimal('100'):
            return iva
    except (InvalidOperation, TypeError):
        pass
    return Decimal('15')


@roles_permitidos('administrador', 'cajero')
def index(request: HttpRequest) -> HttpResponse:
    """Lista pedidos entregados sin factura y facturas emitidas recientes."""
    iva_porcentaje = _obtener_iva_config()
    pendientes_cobro = llamar_funcion(CUR_PEDIDOS_SIN_FACTURA, retorna_tabla=True)
    facturas_recientes = consultar_vista(VW_FACTURACION_DETALLADA, orden='-factura', limite=50)

    total_pendiente = (
        pendientes_cobro[-1]['acumulado_pendiente']
        if pendientes_cobro
        else Decimal('0.00')
    )

    from django.utils import timezone
    ventas_hoy = llamar_funcion(FN_VENTAS_POR_FECHA, [timezone.localdate()]) or Decimal('0.00')

    return render(
        request,
        'facturacion/index.html',
        {
            'pendientes_cobro': pendientes_cobro,
            'total_pendiente': total_pendiente,
            'facturas_recientes': facturas_recientes,
            'ventas_hoy': ventas_hoy,
            'iva_porcentaje': iva_porcentaje,
        },
    )


@roles_permitidos('administrador', 'cajero')
def cobrar(request: HttpRequest, pedido_id: int) -> HttpResponse:
    """
    Muestra el desglose del pedido (fn_desglose_pedido con IVA configurado)
    y emite la factura llamando a sp_generar_factura.
    """
    pedido = get_object_or_404(
        Pedido.objects.select_related('mesa', 'usuario__persona'),
        id=pedido_id,
    )

    factura_existente = Factura.objects.filter(pedido_id=pedido.id).first()
    if factura_existente is not None:
        messages.info(request, f'El pedido #{pedido.id} ya cuenta con la factura #{factura_existente.id}.')
        return redirect('facturacion_detalle', factura_id=factura_existente.id)

    iva_porcentaje = _obtener_iva_config()
    filas_desglose = llamar_funcion(
        FN_DESGLOSE_PEDIDO,
        [pedido.id, iva_porcentaje],
        retorna_tabla=True,
    )
    desglose = filas_desglose[0] if filas_desglose else {
        'subtotal': pedido.total,
        'iva': Decimal('0.00'),
        'total': pedido.total,
    }
    detalles = list(
        DetallePedido.objects.select_related('plato')
        .filter(pedido_id=pedido.id)
        .order_by('id')
    )

    if request.method == 'POST':
        forma_pago = (request.POST.get('forma_pago') or '').strip().lower()
        if forma_pago not in _FORMAS_VALIDAS:
            messages.error(request, 'Selecciona una forma de pago válida.')
        else:
            try:
                llamar_procedimiento(
                    SP_GENERAR_FACTURA,
                    [pedido.id, request.usuario['id'], forma_pago],
                )
                factura_creada = Factura.objects.get(pedido_id=pedido.id)
                messages.success(
                    request,
                    f'Factura #{factura_creada.id} emitida por ${factura_creada.total:.2f} ({forma_pago}).',
                )
                return redirect('facturacion_detalle', factura_id=factura_creada.id)
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))

    return render(
        request,
        'facturacion/cobrar.html',
        {
            'pedido': pedido,
            'detalles': detalles,
            'desglose': desglose,
            'iva_porcentaje': iva_porcentaje,
            'formas_pago': FORMAS_PAGO,
        },
    )


@roles_permitidos('administrador', 'cajero')
def detalle(request: HttpRequest, factura_id: int) -> HttpResponse:
    """Comprobante de factura emitida con desglose de IVA."""
    factura = get_object_or_404(
        Factura.objects.select_related('pedido__mesa', 'pedido__usuario__persona', 'usuario__persona'),
        id=factura_id,
    )
    iva_porcentaje = _obtener_iva_config()
    filas_desglose = llamar_funcion(
        FN_DESGLOSE_PEDIDO,
        [factura.pedido_id, iva_porcentaje],
        retorna_tabla=True,
    )
    desglose = filas_desglose[0] if filas_desglose else {
        'subtotal': factura.total,
        'iva': Decimal('0.00'),
        'total': factura.total,
    }
    detalles = list(
        DetallePedido.objects.select_related('plato')
        .filter(pedido_id=factura.pedido_id)
        .order_by('id')
    )

    # Obtener fecha local ya convertida desde vw_facturacion_detallada
    vista_fac = consultar_vista(VW_FACTURACION_DETALLADA, {'factura': factura.id})
    emitida_local = vista_fac[0]['emitida_local'] if vista_fac else factura.emitida_en

    return render(
        request,
        'facturacion/detalle.html',
        {
            'factura': factura,
            'emitida_local': emitida_local,
            'detalles': detalles,
            'desglose': desglose,
            'iva_porcentaje': iva_porcentaje,
        },
    )
