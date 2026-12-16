"""
Vistas del módulo Reservas (Pantalla 15, administrador y mesero):
- Listado con filtros por cliente, fecha, estado y mesa
- Clasificación del cliente con fn_clasificar_cliente
- Verificación de disponibilidad con fn_mesa_disponible
- Creación mediante CALL sp_crear_reserva(cliente_id, mesa_id, fecha, hora, personas)
- Registro de asistencia / cancelación mediante CALL sp_registrar_asistencia(reserva_id, asistio)
- Cierre en lote de reservas vencidas mediante cur_cerrar_reservas_vencidas()
"""

import logging
from datetime import date, datetime

from django.contrib import messages
from django.db import DatabaseError, connection
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from nucleo.db import (
    CUR_CERRAR_RESERVAS_VENCIDAS,
    FN_CLASIFICAR_CLIENTE,
    FN_MESA_DISPONIBLE,
    SP_CREAR_RESERVA,
    SP_REGISTRAR_ASISTENCIA,
    extraer_mensaje_bd,
    llamar_funcion,
    llamar_procedimiento,
)
from nucleo.decoradores import roles_permitidos
from nucleo.models import Mesa, Pedido, Reserva
from reservas.forms import ReservaCrearForm

logger = logging.getLogger(__name__)

_ESTADOS_RESERVA = {'activa', 'cumplida', 'cancelada'}


def _pedido_activo_mesa(mesa_id: int) -> Pedido | None:
    return (
        Pedido.objects.filter(
            mesa_id=mesa_id,
            estado__in=('pendiente', 'en_preparacion', 'listo'),
        )
        .order_by('id')
        .first()
    )


@roles_permitidos('administrador', 'mesero')
def index(request: HttpRequest) -> HttpResponse:
    """Listado de reservas con búsqueda, filtros y formulario de nueva reserva."""
    busqueda = (request.GET.get('q') or '').strip()
    estado_filtro = (request.GET.get('estado') or '').strip().lower()
    if estado_filtro not in _ESTADOS_RESERVA:
        estado_filtro = ''
    fecha_filtro_raw = (request.GET.get('fecha') or '').strip()
    mesa_filtro_raw = (request.GET.get('mesa_id') or '').strip()

    fecha_filtro = None
    if fecha_filtro_raw:
        try:
            fecha_filtro = date.fromisoformat(fecha_filtro_raw)
        except ValueError:
            fecha_filtro_raw = ''

    qs = Reserva.objects.select_related('cliente__persona', 'mesa').order_by('-fecha', '-hora_inicio', '-id')
    if estado_filtro:
        qs = qs.filter(estado=estado_filtro)
    if fecha_filtro is not None:
        qs = qs.filter(fecha=fecha_filtro)
    if mesa_filtro_raw.isdigit():
        qs = qs.filter(mesa_id=int(mesa_filtro_raw))
    if busqueda:
        qs = qs.filter(
            Q(cliente__persona__nombres__icontains=busqueda)
            | Q(cliente__persona__apellidos__icontains=busqueda)
            | Q(cliente__persona__documento__icontains=busqueda)
        )

    reservas_qs = list(qs[:120])

    # Clasificación por cliente calculada por fn_clasificar_cliente en PostgreSQL
    ids_clientes = sorted({r.cliente_id for r in reservas_qs})
    categorias_cliente: dict[int, str] = {}
    if ids_clientes:
        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT id, fn_clasificar_cliente(id) FROM cliente WHERE id = ANY(%s);',
                [ids_clientes],
            )
            for cid, cat in cursor.fetchall():
                categorias_cliente[int(cid)] = cat or 'nuevo'

    hoy = timezone.localdate()
    reservas_vista = []
    for r in reservas_qs:
        reservas_vista.append({
            'id': r.id,
            'cliente_nombre': f'{r.cliente.persona.nombres} {r.cliente.persona.apellidos}'.strip(),
            'cliente_documento': r.cliente.persona.documento,
            'cliente_categoria': categorias_cliente.get(r.cliente_id, 'nuevo'),
            'mesa_numero': r.mesa.numero,
            'mesa_zona': r.mesa.zona,
            'mesa_capacidad': r.mesa.capacidad,
            'fecha': r.fecha,
            'hora_inicio': r.hora_inicio,
            'num_personas': r.num_personas,
            'estado': r.estado,
            'asistio': r.asistio,
            'es_vencida': r.estado == 'activa' and r.fecha < hoy,
        })

    resumen = {
        'activas': Reserva.objects.filter(estado='activa').count(),
        'hoy': Reserva.objects.filter(fecha=hoy, estado='activa').count(),
        'cumplidas': Reserva.objects.filter(estado='cumplida').count(),
        'canceladas': Reserva.objects.filter(estado='cancelada').count(),
        'vencidas': Reserva.objects.filter(estado='activa', fecha__lt=hoy).count(),
    }

    mesas = list(Mesa.objects.all().order_by('numero'))
    form = ReservaCrearForm(initial={'fecha': hoy.isoformat(), 'hora_inicio': '19:00', 'num_personas': 2})

    return render(
        request,
        'reservas/index.html',
        {
            'reservas': reservas_vista,
            'mesas': mesas,
            'resumen': resumen,
            'busqueda': busqueda,
            'estado_filtro': estado_filtro,
            'fecha_filtro': fecha_filtro_raw,
            'mesa_filtro': mesa_filtro_raw,
            'form': form,
        },
    )


@roles_permitidos('administrador', 'mesero')
def disponibilidad_json(request: HttpRequest) -> JsonResponse:
    """Consulta disponibilidad real de mesa usando fn_mesa_disponible y pedidos activos."""
    mesa_raw = (request.GET.get('mesa_id') or '').strip()
    fecha_raw = (request.GET.get('fecha') or '').strip()
    hora_raw = (request.GET.get('hora') or '').strip()

    if not mesa_raw.isdigit() or not fecha_raw or not hora_raw:
        return JsonResponse(
            {'ok': False, 'error': 'Indica mesa, fecha y hora para verificar disponibilidad.'},
            status=400,
        )

    try:
        fecha_val = date.fromisoformat(fecha_raw)
        hora_val = datetime.strptime(hora_raw[:5], '%H:%M').time()
    except ValueError:
        return JsonResponse({'ok': False, 'error': 'Formato de fecha u hora inválido.'}, status=400)

    mesa = Mesa.objects.filter(id=int(mesa_raw)).first()
    if mesa is None:
        return JsonResponse({'ok': False, 'error': 'La mesa seleccionada no existe.'}, status=404)

    try:
        disponible = bool(llamar_funcion(FN_MESA_DISPONIBLE, [mesa.id, fecha_val, hora_val]))
        hoy = timezone.localdate()
        pedido_activo = _pedido_activo_mesa(mesa.id) if fecha_val == hoy else None
        if pedido_activo is not None:
            disponible = False
            motivo = f'La Mesa #{mesa.numero} tiene un pedido abierto (#{pedido_activo.id} en "{pedido_activo.estado}").'
        elif not disponible:
            motivo = f'La Mesa #{mesa.numero} no está disponible el {fecha_val.strftime("%d/%m/%Y")} a las {hora_val.strftime("%H:%M")}.'
        else:
            motivo = f'Mesa #{mesa.numero} disponible (capacidad máxima {mesa.capacidad} personas).'

        return JsonResponse({
            'ok': True,
            'disponible': disponible,
            'capacidad': mesa.capacidad,
            'mensaje': motivo,
        })
    except DatabaseError as exc:
        return JsonResponse({'ok': False, 'error': extraer_mensaje_bd(exc)}, status=400)


@require_POST
@roles_permitidos('administrador', 'mesero')
def crear(request: HttpRequest) -> HttpResponse:
    """Crea una reserva llamando exclusivamente a CALL sp_crear_reserva."""
    form = ReservaCrearForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        hoy = timezone.localdate()
        # Evitar inconsistencias si la mesa tiene pedido abierto hoy antes de llamar al SP
        if d['fecha'] == hoy:
            ped_activo = _pedido_activo_mesa(d['mesa_id'])
            if ped_activo is not None:
                messages.error(
                    request,
                    f'No se puede reservar para hoy porque la mesa tiene el pedido activo #{ped_activo.id} ({ped_activo.estado}).',
                )
                return redirect('reservas_lista')

        try:
            llamar_procedimiento(
                SP_CREAR_RESERVA,
                [d['cliente_id'], d['mesa_id'], d['fecha'], d['hora_inicio'], d['num_personas']],
            )
            messages.success(
                request,
                f"Reserva registrada correctamente para el {d['fecha'].strftime('%d/%m/%Y')} a las {d['hora_inicio'].strftime('%H:%M')}.",
            )
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)

    return redirect('reservas_lista')


@require_POST
@roles_permitidos('administrador', 'mesero')
def registrar_asistencia(request: HttpRequest, reserva_id: int) -> HttpResponse:
    """
    Registra asistencia o inasistencia/cancelación de una reserva activa
    usando CALL sp_registrar_asistencia(reserva_id, asistio).
    """
    reserva = get_object_or_404(Reserva.objects.select_related('mesa', 'cliente__persona'), id=reserva_id)
    accion = (request.POST.get('asistio') or '').strip().lower()
    if accion not in ('si', 'no'):
        messages.error(request, 'Acción de asistencia inválida.')
        return redirect('reservas_lista')

    if reserva.estado != 'activa':
        messages.error(
            request,
            f'La reserva #{reserva.id} ya está cerrada en estado "{reserva.estado}" y no admite cambios.',
        )
        return redirect('reservas_lista')

    asistio_bool = accion == 'si'
    try:
        llamar_procedimiento(SP_REGISTRAR_ASISTENCIA, [reserva.id, asistio_bool])
        estado_nuevo = 'cumplida (asistió)' if asistio_bool else 'cancelada (no asistió)'
        messages.success(request, f'Reserva #{reserva.id} marcada como {estado_nuevo}.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('reservas_lista')


@require_POST
@roles_permitidos('administrador', 'mesero')
def cerrar_vencidas(request: HttpRequest) -> HttpResponse:
    """Cierra reservas activas de fechas pasadas usando cur_cerrar_reservas_vencidas()."""
    try:
        cerradas = llamar_funcion(CUR_CERRAR_RESERVAS_VENCIDAS, retorna_tabla=True)
        cantidad = len(cerradas)
        if cantidad > 0:
            messages.success(
                request,
                f'Se cerraron {cantidad} reserva(s) vencida(s) mediante cur_cerrar_reservas_vencidas.',
            )
        else:
            messages.info(request, 'No había reservas activas vencidas por cerrar.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('reservas_lista')
