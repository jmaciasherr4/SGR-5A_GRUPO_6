"""
Vistas del módulo Mesas (RF-07):
- Mapa en tiempo real mediante vw_estado_mesas (administrador y mesero)
- Cambio rápido de estado (administrador y mesero)
- Alta, edición y eliminación controlada (solo administrador)
"""

import logging

from django.contrib import messages
from django.db import DatabaseError, IntegrityError, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from mesas.forms import ESTADOS_MESA, MesaForm, ZonaCrearForm, ZonaEliminarForm, ZonaRenombrarForm
from mesas.zonas_service import (
    crear_zona_en_catalogo,
    eliminar_zona_seguro,
    listar_zonas_con_mesas,
    obtener_nombres_zonas_disponibles,
    renombrar_zona_seguro,
)
from nucleo.db import FN_MESA_DISPONIBLE, VW_ESTADO_MESAS, consultar_vista, extraer_mensaje_bd, llamar_funcion
from nucleo.decoradores import roles_permitidos
from nucleo.models import Mesa, Pedido, Reserva

logger = logging.getLogger(__name__)
_ESTADOS_VALIDOS = {k for k, _ in ESTADOS_MESA}


def _zonas_existentes() -> list[str]:
    return obtener_nombres_zonas_disponibles()


def _validar_cambio_estado_mesa(mesa: Mesa, nuevo_estado: str) -> str | None:
    """
    Valida que un cambio manual de estado en mesa no contradiga pedidos activos
    ni reservas activas próximas en PostgreSQL (usa vw_estado_mesas y fn_mesa_disponible).
    Retorna un mensaje de error en español si es incompatible, o None si es válido.
    """
    if nuevo_estado == mesa.estado:
        return None

    # 1. Consultar estado real en la vista programable vw_estado_mesas
    filas = consultar_vista(VW_ESTADO_MESAS, {'mesa': mesa.numero})
    vista_mesa = filas[0] if filas else {}
    pedido_abierto_id = vista_mesa.get('pedido_abierto')

    # Confirmar existencia de pedido activo en ('pendiente', 'en_preparacion', 'listo')
    pedido_activo = (
        Pedido.objects.filter(
            mesa_id=mesa.id,
            estado__in=['pendiente', 'en_preparacion', 'listo'],
        )
        .order_by('id')
        .first()
    )
    if pedido_abierto_id is not None or pedido_activo is not None:
        id_mostrar = pedido_activo.id if pedido_activo else pedido_abierto_id
        estado_pedido = pedido_activo.estado if pedido_activo else 'activo'
        if nuevo_estado != 'ocupada':
            return (
                f'No se puede cambiar la Mesa #{mesa.numero} a "{nuevo_estado}" porque tiene el '
                f'pedido activo #{id_mostrar} (estado: {estado_pedido}). '
                'La mesa permanecerá ocupada hasta que el pedido se facture o se cancele.'
            )

    # 2. Verificar reservas activas próximas (estado='activa', fecha de hoy, ventana de 2 h)
    ahora_local = timezone.localtime(timezone.now())
    hoy = ahora_local.date()
    hora_actual = ahora_local.time()

    # Nota: fn_mesa_disponible devuelve FALSE si la mesa ya está 'ocupada' hoy;
    # por eso cuando está 'libre'/'reservada' usamos fn_mesa_disponible directamente
    # y cuando está 'ocupada' verificamos con fn_mesa_disponible en la fecha/hora de la reserva activa.
    tiene_reserva_proxima = False
    hora_reserva_texto = ''

    reservas_hoy = list(
        Reserva.objects.filter(
            mesa_id=mesa.id,
            fecha=hoy,
            estado='activa',
        ).order_by('hora_inicio')
    )
    for res in reservas_hoy:
        diff_segundos = abs(
            (res.hora_inicio.hour * 3600 + res.hora_inicio.minute * 60 + res.hora_inicio.second)
            - (hora_actual.hour * 3600 + hora_actual.minute * 60 + hora_actual.second)
        )
        if diff_segundos < 7200:
            tiene_reserva_proxima = True
            hora_reserva_texto = res.hora_inicio.strftime('%H:%M')
            break

    if not tiene_reserva_proxima and mesa.estado != 'ocupada':
        # Verificación directa contra la función programable fn_mesa_disponible
        disponible = llamar_funcion(FN_MESA_DISPONIBLE, [mesa.id, hoy, hora_actual])
        if disponible is False:
            tiene_reserva_proxima = True

    if tiene_reserva_proxima and nuevo_estado != 'reservada':
        detalle_hora = f' a las {hora_reserva_texto}' if hora_reserva_texto else ' próxima'
        return (
            f'No se puede cambiar la Mesa #{mesa.numero} a "{nuevo_estado}" porque tiene una '
            f'reserva activa{detalle_hora} hoy. Cierra o atiende la reserva antes de cambiar su estado.'
        )

    return None


@roles_permitidos('administrador', 'mesero')
def index(request: HttpRequest) -> HttpResponse:
    """Mapa de mesas por zona usando vw_estado_mesas con panel de selección."""
    estado_filtro = (request.GET.get('estado') or '').strip().lower()
    if estado_filtro not in _ESTADOS_VALIDOS:
        estado_filtro = ''

    # Datos de la vista programable + ID real de mesa
    filas_vista = consultar_vista(VW_ESTADO_MESAS)
    mesas_orm = {m.numero: m.id for m in Mesa.objects.all()}

    todas_mesas = []
    conteos = {'todas': 0, 'libre': 0, 'ocupada': 0, 'reservada': 0}

    for fila in filas_vista:
        est = fila.get('estado', 'libre')
        conteos['todas'] += 1
        if est in conteos:
            conteos[est] += 1

        mesa_dict = {
            'id': mesas_orm.get(fila['mesa']),
            'numero': fila['mesa'],
            'zona': fila['zona'],
            'capacidad': fila['capacidad'],
            'estado': est,
            'pedido_abierto': fila.get('pedido_abierto'),
            'proxima_reserva': fila.get('proxima_reserva'),
        }
        if not estado_filtro or est == estado_filtro:
            todas_mesas.append(mesa_dict)

    # Agrupar mesas visibles por zona conservando orden
    zonas_map: dict[str, list[dict]] = {}
    for m in todas_mesas:
        zonas_map.setdefault(m['zona'], []).append(m)

    zonas_lista = [
        {'nombre': z, 'mesas': lista}
        for z, lista in zonas_map.items()
    ]

    # Mesa seleccionada en el panel derecho
    mesa_sel_id = request.GET.get('mesa')
    mesa_seleccionada = None
    if mesa_sel_id and mesa_sel_id.isdigit():
        objetivo = int(mesa_sel_id)
        for m in todas_mesas:
            if m['id'] == objetivo:
                mesa_seleccionada = m
                break
    if mesa_seleccionada is None and todas_mesas:
        mesa_seleccionada = todas_mesas[0]

    form_edicion = None
    if mesa_seleccionada and mesa_seleccionada['id']:
        form_edicion = MesaForm(
            initial={
                'numero': mesa_seleccionada['numero'],
                'capacidad': mesa_seleccionada['capacidad'],
                'zona': mesa_seleccionada['zona'],
                'estado': mesa_seleccionada['estado'],
            },
            mesa_id=mesa_seleccionada['id'],
        )

    es_admin = request.usuario.get('rol') == 'administrador'
    return render(
        request,
        'mesas/index.html',
        {
            'zonas_lista': zonas_lista,
            'zonas_sugeridas': _zonas_existentes(),
            'conteos': conteos,
            'estado_filtro': estado_filtro,
            'mesa_seleccionada': mesa_seleccionada,
            'form_edicion': form_edicion,
            'es_admin': es_admin,
        },
    )


@roles_permitidos('administrador', 'mesero')
def zonas(request: HttpRequest) -> HttpResponse:
    """Lista todas las zonas (con mesas y vacías), con búsqueda y acciones CRUD para administrador."""
    q = (request.GET.get('q') or '').strip()
    todas_zonas, _ = listar_zonas_con_mesas('')
    zonas_filtradas, resumen = listar_zonas_con_mesas(q)
    nombres_destino = [z['zona'] for z in todas_zonas]
    for z in zonas_filtradas:
        z['destinos_disponibles'] = [n for n in nombres_destino if n.casefold() != z['zona'].casefold()]

    es_admin = request.usuario.get('rol') == 'administrador'
    return render(
        request,
        'mesas/zonas.html',
        {
            'zonas': zonas_filtradas,
            'resumen': resumen,
            'q': q,
            'form_crear': ZonaCrearForm(),
            'es_admin': es_admin,
        },
    )


@require_POST
@roles_permitidos('administrador')
def crear_zona(request: HttpRequest) -> HttpResponse:
    """Registra una nueva zona sin duplicados (insensible a mayúsculas y espacios)."""
    form = ZonaCrearForm(request.POST)
    if not form.is_valid():
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)
        return redirect('mesas_zonas')

    try:
        ok, msg = crear_zona_en_catalogo(form.cleaned_data['nombre'], usuario_id=request.usuario.get('id'))
        if ok:
            messages.success(request, msg)
        else:
            messages.error(request, msg)
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('mesas_zonas')


@require_POST
@roles_permitidos('administrador')
def renombrar_zona(request: HttpRequest) -> HttpResponse:
    """Renombra una zona y actualiza todas las mesas correspondientes en una transacción."""
    form = ZonaRenombrarForm(request.POST)
    if not form.is_valid():
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)
        return redirect('mesas_zonas')

    try:
        ok, msg = renombrar_zona_seguro(
            form.cleaned_data['zona_actual'],
            form.cleaned_data['zona_nueva'],
            usuario_id=request.usuario.get('id'),
        )
        if ok:
            messages.success(request, msg)
        else:
            messages.error(request, msg)
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('mesas_zonas')


@require_POST
@roles_permitidos('administrador')
def eliminar_zona(request: HttpRequest) -> HttpResponse:
    """Elimina una zona vacía o reasigna sus mesas antes de eliminarla de forma transaccional."""
    form = ZonaEliminarForm(request.POST)
    if not form.is_valid():
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)
        return redirect('mesas_zonas')

    try:
        ok, msg = eliminar_zona_seguro(
            form.cleaned_data['zona_eliminar'],
            form.cleaned_data.get('zona_destino', ''),
            usuario_id=request.usuario.get('id'),
        )
        if ok:
            messages.success(request, msg)
        else:
            messages.error(request, msg)
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('mesas_zonas')


@roles_permitidos('administrador')
def crear(request: HttpRequest) -> HttpResponse:
    """Crea una nueva mesa validando número único y capacidad > 0."""
    if request.method == 'POST':
        form = MesaForm(request.POST)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                with transaction.atomic():
                    nueva = Mesa.objects.create(
                        numero=datos['numero'],
                        capacidad=datos['capacidad'],
                        zona=datos['zona'],
                        estado=datos['estado'],
                    )
                messages.success(request, f'Mesa #{nueva.numero} creada correctamente.')
                return redirect(f'/mesas/?mesa={nueva.id}')
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))
    else:
        form = MesaForm()

    return render(
        request,
        'mesas/formulario.html',
        {'form': form, 'es_edicion': False, 'zonas_sugeridas': _zonas_existentes()},
    )


@roles_permitidos('administrador')
def editar(request: HttpRequest, mesa_id: int) -> HttpResponse:
    """Edita número, capacidad, zona o estado de una mesa existente."""
    mesa = get_object_or_404(Mesa, id=mesa_id)

    if request.method == 'POST':
        form = MesaForm(request.POST, mesa_id=mesa.id)
        if form.is_valid():
            datos = form.cleaned_data
            error_estado = _validar_cambio_estado_mesa(mesa, datos['estado'])
            if error_estado:
                messages.error(request, error_estado)
                return redirect(f'/mesas/?mesa={mesa.id}')
            try:
                with transaction.atomic():
                    mesa.numero = datos['numero']
                    mesa.capacidad = datos['capacidad']
                    mesa.zona = datos['zona']
                    mesa.estado = datos['estado']
                    mesa.save(update_fields=['numero', 'capacidad', 'zona', 'estado'])
                messages.success(request, f'Mesa #{mesa.numero} actualizada correctamente.')
                return redirect(f'/mesas/?mesa={mesa.id}')
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))
        else:
            for err_list in form.errors.values():
                for err in err_list:
                    messages.error(request, err)
            return redirect(f'/mesas/?mesa={mesa.id}')
    else:
        form = MesaForm(
            initial={
                'numero': mesa.numero,
                'capacidad': mesa.capacidad,
                'zona': mesa.zona,
                'estado': mesa.estado,
            },
            mesa_id=mesa.id,
        )

    return render(
        request,
        'mesas/formulario.html',
        {'form': form, 'mesa': mesa, 'es_edicion': True, 'zonas_sugeridas': _zonas_existentes()},
    )


@require_POST
@roles_permitidos('administrador', 'mesero')
def cambiar_estado(request: HttpRequest, mesa_id: int) -> HttpResponse:
    """Cambio rápido de estado de la mesa (libre / ocupada / reservada)."""
    mesa = get_object_or_404(Mesa, id=mesa_id)
    nuevo_estado = (request.POST.get('estado') or '').strip().lower()

    if nuevo_estado not in _ESTADOS_VALIDOS:
        messages.error(request, 'El estado seleccionado no es válido.')
        return redirect(f'/mesas/?mesa={mesa.id}')

    error_estado = _validar_cambio_estado_mesa(mesa, nuevo_estado)
    if error_estado:
        messages.error(request, error_estado)
        return redirect(f'/mesas/?mesa={mesa.id}')

    try:
        with transaction.atomic():
            mesa.estado = nuevo_estado
            mesa.save(update_fields=['estado'])
        messages.success(request, f'Mesa #{mesa.numero} marcada como "{nuevo_estado}".')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect(f'/mesas/?mesa={mesa.id}')


@require_POST
@roles_permitidos('administrador')
def eliminar(request: HttpRequest, mesa_id: int) -> HttpResponse:
    """Elimina la mesa solo si no tiene pedidos ni reservas asociadas."""
    mesa = get_object_or_404(Mesa, id=mesa_id)
    numero = mesa.numero

    try:
        with transaction.atomic():
            mesa.delete()
        messages.success(request, f'Mesa #{numero} eliminada correctamente.')
    except IntegrityError:
        messages.warning(
            request,
            f'No se puede eliminar la Mesa #{numero} porque tiene pedidos o reservas históricas asociadas.',
        )
    except DatabaseError as exc:
        logger.error('Error al eliminar mesa %s: %s', mesa_id, type(exc).__name__)
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('mesas_lista')
