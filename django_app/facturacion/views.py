"""
Vistas del módulo Facturación (C, D y J):
- Vista inicial por pestañas (En mesa como tarjetas + Para llevar) usando
  cur_pedidos_sin_factura() y vw_estado_mesas
- Historial de facturas emitidas bajo demanda (vw_facturacion_detallada con detalle_pagos)
  con búsqueda, filtro de fechas y paginación
- Pagos mixtos vía CALL sp_generar_factura(pedido_id, cajero_id, Jsonb(pagos))
- Desglose tributario con fn_desglose_pedido(pedido_id, iva_configurado)
- Envío opcional de comprobante por correo sin bloquear nunca la facturación
"""

import logging
from datetime import date
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.db import DatabaseError, connection
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from psycopg.types.json import Jsonb

from facturacion.pdf import generar_pdf_factura, nombre_archivo_factura_pdf
from nucleo.configuracion import obtener_config
from nucleo.db import (
    CUR_PEDIDOS_SIN_FACTURA,
    FN_DESGLOSE_PEDIDO,
    FN_VENTAS_POR_FECHA,
    SP_GENERAR_FACTURA,
    VW_ESTADO_MESAS,
    VW_FACTURACION_DETALLADA,
    consultar_vista,
    extraer_mensaje_bd,
    llamar_funcion,
    llamar_procedimiento,
)
from nucleo.decoradores import roles_permitidos
from nucleo.models import DetallePedido, Factura, FacturaPago, Pedido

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


def _enviar_comprobante_habilitado() -> bool:
    config = obtener_config()
    return str(config.get('enviar_comprobante', 'true')).strip().lower() in ('1', 'true', 'yes', 'si')


def _desglose_fallback(total: Decimal, iva_porcentaje: Decimal) -> dict:
    total_q = Decimal(str(total)).quantize(Decimal('0.01'))
    factor = Decimal('1') + (iva_porcentaje / Decimal('100'))
    subtotal = (total_q / factor).quantize(Decimal('0.01')) if factor > 0 else total_q
    return {
        'subtotal': subtotal,
        'iva': total_q - subtotal,
        'total': total_q,
    }


def _obtener_datos_factura(factura: Factura) -> dict:
    iva_porcentaje = _obtener_iva_config()
    filas_desglose = llamar_funcion(
        FN_DESGLOSE_PEDIDO,
        [factura.pedido_id, iva_porcentaje],
        retorna_tabla=True,
    )
    desglose = filas_desglose[0] if filas_desglose else _desglose_fallback(factura.total, iva_porcentaje)
    detalles = list(
        DetallePedido.objects.select_related('plato')
        .filter(pedido_id=factura.pedido_id)
        .order_by('id')
    )
    for d in detalles:
        d.subtotal_linea = (d.cantidad * d.precio_unitario).quantize(Decimal('0.01'))
    pagos = list(FacturaPago.objects.filter(factura_id=factura.id).order_by('id'))
    vista_fac = consultar_vista(VW_FACTURACION_DETALLADA, {'factura': factura.id})
    fila_vista = vista_fac[0] if vista_fac else {}
    emitida_local = fila_vista.get('emitida_local') or factura.emitida_en
    detalle_pagos_txt = fila_vista.get('detalle_pagos') or ''
    return {
        'iva_porcentaje': iva_porcentaje,
        'desglose': desglose,
        'detalles': detalles,
        'pagos': pagos,
        'emitida_local': emitida_local,
        'detalle_pagos_txt': detalle_pagos_txt,
    }


def _enviar_comprobante_correo(
    factura: Factura,
    correo_destino: str,
    datos_factura: dict,
    config: dict,
) -> tuple[bool, str | None]:
    """Envía el comprobante en texto plano al correo indicado; captura cualquier fallo."""
    destino = (correo_destino or '').strip()
    try:
        validate_email(destino)
    except ValidationError:
        return False, 'La dirección de correo electrónico no tiene un formato válido.'

    nombre_sitio = config.get('nombre_restaurante', 'Sistema de Gestión de Restaurante')
    pedido = factura.pedido
    destino_txt = f'Mesa {pedido.mesa.numero:02d}' if (pedido.tipo == 'mesa' and pedido.mesa) else 'Para llevar'
    fecha_txt = datos_factura['emitida_local'].strftime('%d/%m/%Y %H:%M')

    lineas = [
        f'{nombre_sitio}',
        f'Comprobante de Factura #{factura.id}',
        f'Fecha (Guayaquil): {fecha_txt}',
        f'Pedido: #{pedido.id} ({destino_txt})',
        '-' * 48,
        'Detalle de consumo:',
    ]
    for d in datos_factura['detalles']:
        lineas.append(
            f'  {d.cantidad} x {d.plato.nombre}  (${d.precio_unitario:.2f}) = ${d.subtotal_linea:.2f}'
        )
    lineas.append('-' * 48)
    des = datos_factura['desglose']
    lineas.append(f"Subtotal (sin IVA): ${Decimal(str(des['subtotal'])):.2f}")
    lineas.append(f"IVA incluido ({datos_factura['iva_porcentaje']}%): ${Decimal(str(des['iva'])):.2f}")
    lineas.append(f'TOTAL FACTURADO: ${factura.total:.2f}')
    lineas.append('')
    lineas.append('Formas de pago:')
    if datos_factura['pagos']:
        for pg in datos_factura['pagos']:
            lineas.append(f'  - {pg.forma_pago.capitalize()}: ${pg.monto:.2f}')
    else:
        lineas.append(f'  - {factura.forma_pago.capitalize()}: ${factura.total:.2f}')
    lineas.append('')
    lineas.append('Gracias por su preferencia.')

    try:
        pdf_bytes = generar_pdf_factura(factura, datos_factura, config)
        nombre_pdf = nombre_archivo_factura_pdf(factura)
        correo = EmailMessage(
            subject=f'Comprobante Factura #{factura.id} - {nombre_sitio}',
            body='\n'.join(lineas),
            from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'no-reply@restaurante.local'),
            to=[destino],
        )
        correo.attach(nombre_pdf, pdf_bytes, 'application/pdf')
        correo.send(fail_silently=False)
        return True, None
    except Exception as exc:
        logger.warning('No se pudo enviar comprobante factura #%s por correo: %s', factura.id, exc)
        return False, f'No se pudo enviar el correo: {exc}'


@roles_permitidos('administrador', 'cajero')
def index(request: HttpRequest) -> HttpResponse:
    """
    Vista inicial de facturación:
    - Pestañas En mesa (tarjetas) y Para llevar desde cur_pedidos_sin_factura()
    - Filtro Solo por cobrar activo por defecto
    - Facturas emitidas cargadas únicamente bajo demanda (?ver_facturas=1)
    """
    tab = (request.GET.get('tab') or 'mesa').strip().lower()
    if tab not in ('mesa', 'llevar'):
        tab = 'mesa'

    solo_cobrar = request.GET.get('solo_cobrar', '1') != '0'
    mesa_sel_raw = (request.GET.get('mesa') or '').strip()
    ver_facturas = request.GET.get('ver_facturas') == '1'

    iva_porcentaje = _obtener_iva_config()
    pendientes_cobro = llamar_funcion(CUR_PEDIDOS_SIN_FACTURA, retorna_tabla=True)
    total_pendiente = (
        pendientes_cobro[-1]['acumulado_pendiente']
        if pendientes_cobro
        else Decimal('0.00')
    )
    ventas_hoy = llamar_funcion(FN_VENTAS_POR_FECHA, [timezone.localdate()]) or Decimal('0.00')

    # Agrupar pedidos pendientes por mesa vs para llevar
    pendientes_por_mesa: dict[int, list[dict]] = {}
    pendientes_llevar: list[dict] = []
    for item in pendientes_cobro:
        if item.get('tipo') == 'mesa' and item.get('mesa') is not None:
            pendientes_por_mesa.setdefault(int(item['mesa']), []).append(item)
        else:
            pendientes_llevar.append(item)

    filas_mesas = consultar_vista(VW_ESTADO_MESAS)
    tarjetas_mesas = []
    for fm in filas_mesas:
        num = int(fm['mesa'])
        pedidos_m = pendientes_por_mesa.get(num, [])
        monto_m = sum((Decimal(str(p['total'])) for p in pedidos_m), Decimal('0.00'))
        tiene_cobro = len(pedidos_m) > 0
        if solo_cobrar and not tiene_cobro:
            continue
        tarjetas_mesas.append({
            'numero': num,
            'zona': fm['zona'],
            'capacidad': fm['capacidad'],
            'estado': fm['estado'],
            'pedidos': pedidos_m,
            'cantidad_pendientes': len(pedidos_m),
            'total_pendiente': monto_m,
            'tiene_cobro': tiene_cobro,
        })

    mesa_seleccionada = None
    if mesa_sel_raw.isdigit():
        num_buscado = int(mesa_sel_raw)
        mesa_seleccionada = next((m for m in tarjetas_mesas if m['numero'] == num_buscado), None)
    if mesa_seleccionada is None:
        mesa_seleccionada = next((m for m in tarjetas_mesas if m['tiene_cobro']), None)
        if mesa_seleccionada is None and tarjetas_mesas:
            mesa_seleccionada = tarjetas_mesas[0]

    # Historial de facturas emitido únicamente bajo demanda
    facturas_page = None
    fq = (request.GET.get('fq') or '').strip()
    fdesde_raw = (request.GET.get('fdesde') or '').strip()
    fhasta_raw = (request.GET.get('fhasta') or '').strip()
    total_facturas_filtradas = 0

    if ver_facturas:
        condiciones = ['1=1']
        params: list = []
        if fq:
            if fq.lstrip('#').isdigit():
                num_f = int(fq.lstrip('#'))
                condiciones.append('(factura = %s OR pedido = %s OR mesa = %s)')
                params.extend([num_f, num_f, num_f])
            else:
                patron = f'%{fq}%'
                condiciones.append(
                    "(cajero ILIKE %s OR mesero ILIKE %s OR forma_pago ILIKE %s OR COALESCE(detalle_pagos, '') ILIKE %s)"
                )
                params.extend([patron, patron, patron, patron])
        if fdesde_raw:
            try:
                fdesde = date.fromisoformat(fdesde_raw)
                condiciones.append('emitida_local::DATE >= %s')
                params.append(fdesde)
            except ValueError:
                fdesde_raw = ''
        if fhasta_raw:
            try:
                fhasta = date.fromisoformat(fhasta_raw)
                condiciones.append('emitida_local::DATE <= %s')
                params.append(fhasta)
            except ValueError:
                fhasta_raw = ''

        where_sql = ' AND '.join(condiciones)
        with connection.cursor() as cursor:
            cursor.execute(
                f'''
                SELECT factura, emitida_local, pedido, tipo, mesa, cajero, mesero,
                       forma_pago, total, detalle_pagos
                FROM vw_facturacion_detallada
                WHERE {where_sql}
                ORDER BY factura DESC;
                ''',
                params,
            )
            cols = [c[0] for c in cursor.description]
            lista_facturas = [dict(zip(cols, r)) for r in cursor.fetchall()]

        total_facturas_filtradas = len(lista_facturas)
        paginador = Paginator(lista_facturas, 20)
        facturas_page = paginador.get_page(request.GET.get('fpage'))

    return render(
        request,
        'facturacion/index.html',
        {
            'tab': tab,
            'solo_cobrar': solo_cobrar,
            'pendientes_cobro': pendientes_cobro,
            'pendientes_mesa_count': sum(len(v) for v in pendientes_por_mesa.values()),
            'pendientes_llevar': pendientes_llevar,
            'tarjetas_mesas': tarjetas_mesas,
            'mesa_seleccionada': mesa_seleccionada,
            'total_pendiente': total_pendiente,
            'ventas_hoy': ventas_hoy,
            'iva_porcentaje': iva_porcentaje,
            'ver_facturas': ver_facturas,
            'facturas_page': facturas_page,
            'total_facturas_filtradas': total_facturas_filtradas,
            'fq': fq,
            'fdesde': fdesde_raw,
            'fhasta': fhasta_raw,
        },
    )


def _extraer_pagos_post(request: HttpRequest, total_pedido: Decimal) -> tuple[list[dict] | None, str | None]:
    """
    Construye y valida la lista de pagos enviada desde el formulario de cobro mixto
    (o desde un campo simple `forma_pago` por compatibilidad).
    """
    formas = request.POST.getlist('pagos_forma')
    montos = request.POST.getlist('pagos_monto')

    if not formas and not montos and 'forma_pago' in request.POST:
        forma_simple = (request.POST.get('forma_pago') or '').strip().lower()
        if forma_simple not in _FORMAS_VALIDAS:
            return None, 'Selecciona una forma de pago válida.'
        return [{'forma_pago': forma_simple, 'monto': float(total_pedido.quantize(Decimal('0.01')))}], None

    if len(formas) != len(montos) or not formas:
        return None, 'Debes indicar al menos una línea de pago válida.'

    pagos_limpios: list[dict] = []
    suma = Decimal('0.00')
    for idx, (f_raw, m_raw) in enumerate(zip(formas, montos), start=1):
        forma = (f_raw or '').strip().lower()
        if forma not in _FORMAS_VALIDAS:
            return None, f'La forma de pago en la línea {idx} no es válida.'
        monto_txt = str(m_raw or '').strip()
        if not monto_txt:
            return None, f'El monto de la línea {idx} está vacío; complétalo o elimina la línea.'
        try:
            monto = Decimal(monto_txt.replace(',', '.')).quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError):
            return None, f'El monto de la línea {idx} no es válido.'
        if monto <= Decimal('0.00'):
            return None, f'El monto de la línea {idx} debe ser mayor que cero.'
        suma += monto
        pagos_limpios.append({'forma_pago': forma, 'monto': float(monto)})

    total_objetivo = total_pedido.quantize(Decimal('0.01'))
    diferencia = suma - total_objetivo
    if diferencia < Decimal('0.00'):
        return (
            None,
            f'Importe insuficiente: asignaste ${suma:.2f} de ${total_objetivo:.2f} (faltan ${abs(diferencia):.2f}).',
        )
    if diferencia > Decimal('0.00'):
        return (
            None,
            f'Importe excedente: asignaste ${suma:.2f} para una factura de ${total_objetivo:.2f} (excedente: ${diferencia:.2f}).',
        )

    return pagos_limpios, None


def _reconstruir_pagos_previos(request: HttpRequest, total_punto: str) -> list[dict]:
    formas = request.POST.getlist('pagos_forma')
    montos = request.POST.getlist('pagos_monto')
    if not formas or len(formas) != len(montos):
        return [{'forma_pago': 'efectivo', 'monto': total_punto}]
    resultado = []
    for f_raw, m_raw in zip(formas, montos):
        forma = (f_raw or '').strip().lower()
        if forma not in _FORMAS_VALIDAS:
            forma = 'efectivo'
        m_txt = str(m_raw or '').strip().replace(',', '.')
        resultado.append({'forma_pago': forma, 'monto': m_txt})
    return resultado


@roles_permitidos('administrador', 'cajero')
def cobrar(request: HttpRequest, pedido_id: int) -> HttpResponse:
    """
    Muestra el desglose del pedido (fn_desglose_pedido), permite configurar pagos mixtos
    con JSONB y emite la factura llamando a sp_generar_factura(pedido_id, cajero_id, Jsonb(pagos)).
    Luego, si se solicitó envío por correo, intenta enviarlo sin bloquear jamás la factura.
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
    desglose = filas_desglose[0] if filas_desglose else _desglose_fallback(pedido.total, iva_porcentaje)
    total_objetivo = Decimal(str(desglose['total'])).quantize(Decimal('0.01'))
    total_factura_punto = f'{total_objetivo:.2f}'

    detalles = list(
        DetallePedido.objects.select_related('plato')
        .filter(pedido_id=pedido.id)
        .order_by('id')
    )
    for d in detalles:
        d.subtotal_linea = (d.cantidad * d.precio_unitario).quantize(Decimal('0.01'))
    enviar_por_defecto = _enviar_comprobante_habilitado()
    correo_previo = ''
    cliente_previo = ''
    pagos_previos = [{'forma_pago': 'efectivo', 'monto': total_factura_punto}]

    if request.method == 'POST':
        correo_previo = (request.POST.get('correo_destino') or '').strip()
        cliente_previo = (request.POST.get('cliente_busqueda') or '').strip()
        quiere_enviar = request.POST.get('enviar_comprobante_chk') == '1'
        pagos_previos = _reconstruir_pagos_previos(request, total_factura_punto)

        pagos_lista, err_pagos = _extraer_pagos_post(request, total_objetivo)
        if err_pagos is not None or pagos_lista is None:
            messages.error(request, err_pagos or 'Los pagos ingresados no son válidos.')
        else:
            try:
                llamar_procedimiento(
                    SP_GENERAR_FACTURA,
                    [pedido.id, request.usuario['id'], Jsonb(pagos_lista)],
                )
                factura_creada = Factura.objects.get(pedido_id=pedido.id)
                messages.success(
                    request,
                    f'Factura #{factura_creada.id} emitida por ${factura_creada.total:.2f} ({factura_creada.forma_pago}).',
                )

                # Envío opcional de comprobante DESPUÉS de confirmar la factura
                if quiere_enviar and correo_previo:
                    config = obtener_config()
                    datos_fac = _obtener_datos_factura(factura_creada)
                    enviado, err_mail = _enviar_comprobante_correo(
                        factura_creada, correo_previo, datos_fac, config
                    )
                    if enviado:
                        messages.info(request, f'Comprobante enviado por correo a {correo_previo}.')
                    else:
                        messages.warning(
                            request,
                            f'Factura emitida correctamente, pero falló el envío por correo ({err_mail}). Puedes reintentar desde aquí.',
                        )
                elif quiere_enviar and not correo_previo:
                    messages.warning(
                        request,
                        'Factura emitida correctamente. No se indicó correo de destino; puedes enviarlo desde esta pantalla.',
                    )

                destino_url = f'/facturacion/{factura_creada.id}/'
                if correo_previo:
                    from urllib.parse import quote
                    destino_url += f'?correo={quote(correo_previo)}'
                return redirect(destino_url)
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
            'enviar_por_defecto': enviar_por_defecto,
            'correo_previo': correo_previo,
            'cliente_previo': cliente_previo,
            'total_factura_punto': total_factura_punto,
            'pagos_previos': pagos_previos,
        },
    )


@roles_permitidos('administrador', 'cajero')
def detalle(request: HttpRequest, factura_id: int) -> HttpResponse:
    """Comprobante imprimible de factura emitida con desglose de IVA, pagos y reenvío por correo."""
    factura = get_object_or_404(
        Factura.objects.select_related('pedido__mesa', 'pedido__usuario__persona', 'usuario__persona'),
        id=factura_id,
    )
    datos_fac = _obtener_datos_factura(factura)
    correo_sugerido = (request.GET.get('correo') or '').strip()

    return render(
        request,
        'facturacion/detalle.html',
        {
            'factura': factura,
            'emitida_local': datos_fac['emitida_local'],
            'detalles': datos_fac['detalles'],
            'desglose': datos_fac['desglose'],
            'pagos': datos_fac['pagos'],
            'detalle_pagos_txt': datos_fac['detalle_pagos_txt'],
            'iva_porcentaje': datos_fac['iva_porcentaje'],
            'correo_sugerido': correo_sugerido,
        },
    )


@require_POST
@roles_permitidos('administrador', 'cajero')
def enviar_correo_factura(request: HttpRequest, factura_id: int) -> HttpResponse:
    """Reenvía o envía por primera vez el comprobante de una factura ya emitida."""
    factura = get_object_or_404(
        Factura.objects.select_related('pedido__mesa', 'pedido__usuario__persona', 'usuario__persona'),
        id=factura_id,
    )
    correo_destino = (request.POST.get('correo_destino') or '').strip()
    config = obtener_config()
    datos_fac = _obtener_datos_factura(factura)
    enviado, err_mail = _enviar_comprobante_correo(factura, correo_destino, datos_fac, config)
    if enviado:
        messages.success(request, f'Comprobante de la factura #{factura.id} enviado a {correo_destino}.')
    else:
        messages.error(request, err_mail or 'No se pudo enviar el comprobante por correo.')

    from urllib.parse import quote
    return redirect(f'/facturacion/{factura.id}/?correo={quote(correo_destino)}')
