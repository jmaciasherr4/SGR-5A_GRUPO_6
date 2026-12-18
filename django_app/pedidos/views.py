"""
Vistas del módulo Pedidos y Cocina (RF-09, RF-10, RF-11):
- Pedidos: abrir con sp_abrir_pedido, agregar ítems con sp_agregar_item_pedido,
  editar/eliminar ítems en estado pendiente (los disparadores validan y recalculan total),
  cancelar solo en pendiente con sp_cancelar_pedido, y entregar (listo -> entregado).
- Cocina: tablero en tiempo real desde vw_pedidos_cocina + cur_pedidos_demorados,
  auto-actualización JSON cada 3 s y avance controlado por rol con sp_avanzar_estado_pedido.
"""

import logging
from decimal import Decimal

from django.contrib import messages
from django.db import DatabaseError, connection, transaction
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from menu.views import _resolver_imagen_plato
from nucleo.configuracion import obtener_config
from nucleo.db import (
    CUR_PEDIDOS_DEMORADOS,
    FN_VENTAS_POR_FECHA,
    SP_ABRIR_PEDIDO,
    SP_AGREGAR_ITEM_PEDIDO,
    SP_AVANZAR_ESTADO_PEDIDO,
    SP_CANCELAR_PEDIDO,
    VW_PEDIDOS_COCINA,
    consultar_vista,
    extraer_mensaje_bd,
    llamar_funcion,
    llamar_procedimiento,
)
from nucleo.decoradores import roles_permitidos
from nucleo.models import CategoriaMenu, DetallePedido, HistorialEstadoPedido, Mesa, Pedido, Plato

logger = logging.getLogger(__name__)

_ESTADOS_PEDIDO = {'pendiente', 'en_preparacion', 'listo', 'entregado', 'cancelado'}


def _es_ajax(request: HttpRequest) -> bool:
    return request.headers.get('X-Requested-With') == 'XMLHttpRequest'


def _obtener_minutos_alerta() -> int:
    config = obtener_config()
    try:
        val = int(config.get('minutos_alerta_pedido', 20))
        return val if val > 0 else 20
    except (ValueError, TypeError):
        return 20


def _obtener_refresco_cocina() -> int:
    config = obtener_config()
    try:
        val = int(config.get('refresco_cocina_segundos', 15))
        return val if val >= 3 else 15
    except (ValueError, TypeError):
        return 15


def _construir_datos_cocina(rol_actual: str) -> dict:
    """
    Obtiene los pedidos para el tablero de cocina usando vw_pedidos_cocina
    (pendiente / en_preparacion) y cur_pedidos_demorados(minutos_alerta),
    más los pedidos en estado 'listo'.
    """
    minutos_alerta = _obtener_minutos_alerta()
    filas_cocina = consultar_vista(VW_PEDIDOS_COCINA)
    filas_demora = llamar_funcion(CUR_PEDIDOS_DEMORADOS, [minutos_alerta], retorna_tabla=True)
    mapa_demora = {f['pedido_id']: f for f in filas_demora}

    pendientes = []
    en_preparacion = []

    for fila in filas_cocina:
        pid = fila['pedido_id']
        info_demora = mapa_demora.get(pid, {})
        minutos_espera = float(info_demora.get('minutos_espera') or fila.get('minutos_espera') or 0)
        nivel = info_demora.get('nivel') or ('CRÍTICO' if minutos_espera > minutos_alerta else 'NORMAL')

        tarjeta = {
            'id': pid,
            'estado': fila['estado'],
            'tipo': fila['tipo'],
            'mesa': fila['mesa'],
            'items_texto': fila.get('items') or '',
            'minutos_espera': round(minutos_espera),
            'nivel': nivel,
            'demorado': nivel == 'CRÍTICO' or minutos_espera > minutos_alerta,
        }
        if fila['estado'] == 'pendiente':
            pendientes.append(tarjeta)
        elif fila['estado'] == 'en_preparacion':
            en_preparacion.append(tarjeta)

    # Columna Listo: últimos pedidos listos para entregar
    qs_listos = (
        Pedido.objects.select_related('mesa')
        .prefetch_related('detallepedido_set__plato')
        .filter(estado='listo')
        .order_by('creado_en')[:30]
    )
    listos = []
    ahora = timezone.now()
    for p in qs_listos:
        items_txt = ', '.join(
            f'{d.plato.nombre} x{d.cantidad}' for d in p.detallepedido_set.all()
        )
        minutos_esp = max(0, round((ahora - p.creado_en).total_seconds() / 60))
        listos.append({
            'id': p.id,
            'estado': p.estado,
            'tipo': p.tipo,
            'mesa': p.mesa.numero if p.mesa else None,
            'items_texto': items_txt,
            'minutos_espera': minutos_esp,
            'nivel': 'NORMAL',
            'demorado': False,
        })

    return {
        'pendientes': pendientes,
        'en_preparacion': en_preparacion,
        'listos': listos,
        'minutos_alerta': minutos_alerta,
        'refresco_cocina_segundos': _obtener_refresco_cocina(),
        'puede_cocinar': rol_actual in ('administrador', 'cocinero'),
        'puede_entregar': rol_actual in ('administrador', 'mesero'),
        'timestamp': timezone.localtime(ahora).strftime('%H:%M:%S'),
    }


# ----------------------------------------------------------------------------
# VISTAS DE PEDIDOS (Administrador y Mesero)
# ----------------------------------------------------------------------------

@roles_permitidos('administrador', 'mesero')
def index(request: HttpRequest) -> HttpResponse:
    """Listado de pedidos con pestañas En mesa / Para llevar, filtros por estado, búsqueda y paginación."""
    from django.core.paginator import Paginator

    estado_filtro = (request.GET.get('estado') or '').strip().lower()
    if estado_filtro not in _ESTADOS_PEDIDO:
        estado_filtro = ''

    tipo_filtro = (request.GET.get('tipo') or '').strip().lower()
    if tipo_filtro not in ('mesa', 'llevar'):
        tipo_filtro = ''

    busqueda = (request.GET.get('q') or '').strip()

    qs = Pedido.objects.select_related('mesa', 'usuario__persona').order_by('-id')
    if estado_filtro:
        qs = qs.filter(estado=estado_filtro)
    if tipo_filtro:
        qs = qs.filter(tipo=tipo_filtro)
    if busqueda:
        if busqueda.lstrip('#').isdigit():
            num = int(busqueda.lstrip('#'))
            qs = qs.filter(Q(id=num) | Q(mesa__numero=num))
        else:
            qs = qs.filter(
                Q(usuario__persona__nombres__icontains=busqueda)
                | Q(usuario__persona__apellidos__icontains=busqueda)
                | Q(usuario__username__icontains=busqueda)
            )

    paginador = Paginator(qs, 25)
    page_obj = paginador.get_page(request.GET.get('page'))
    pedidos = list(page_obj.object_list)

    # Métricas resumen
    resumen = {
        'pendientes': Pedido.objects.filter(estado='pendiente').count(),
        'en_preparacion': Pedido.objects.filter(estado='en_preparacion').count(),
        'listos': Pedido.objects.filter(estado='listo').count(),
        'en_mesa_abiertos': Pedido.objects.filter(tipo='mesa', estado__in=('pendiente', 'en_preparacion', 'listo')).count(),
        'para_llevar_abiertos': Pedido.objects.filter(tipo='llevar', estado__in=('pendiente', 'en_preparacion', 'listo')).count(),
        'vendido_hoy': Decimal('0.00'),
    }
    try:
        ventas = llamar_funcion(FN_VENTAS_POR_FECHA, [timezone.localdate()])
        if ventas is not None:
            resumen['vendido_hoy'] = ventas
    except DatabaseError:
        pass

    return render(
        request,
        'pedidos/index.html',
        {
            'pedidos': pedidos,
            'page_obj': page_obj,
            'resumen': resumen,
            'estado_filtro': estado_filtro,
            'tipo_filtro': tipo_filtro,
            'busqueda': busqueda,
        },
    )


@roles_permitidos('administrador', 'mesero')
def nuevo(request: HttpRequest) -> HttpResponse:
    """
    Crea un pedido nuevo llamando a sp_abrir_pedido + sp_agregar_item_pedido
    dentro de una transacción atómica. Solo muestra platos activos.
    """
    categorias = list(CategoriaMenu.objects.all().order_by('id'))
    platos_qs = Plato.objects.select_related('categoria').filter(activo=True).order_by('categoria_id', 'nombre')
    platos = [
        {
            'id': p.id,
            'nombre': p.nombre,
            'descripcion': p.descripcion or '',
            'precio': p.precio,
            'categoria_id': p.categoria_id,
            'categoria_nombre': p.categoria.nombre,
            'imagen_static': _resolver_imagen_plato(p.nombre),
        }
        for p in platos_qs
    ]
    mesas_disponibles = list(Mesa.objects.exclude(estado='ocupada').order_by('numero'))

    if request.method == 'POST':
        tipo = (request.POST.get('tipo') or 'mesa').strip().lower()
        mesa_id_raw = (request.POST.get('mesa_id') or '').strip()
        comensales_raw = (request.POST.get('num_comensales') or '1').strip()

        mesa_id = int(mesa_id_raw) if tipo == 'mesa' and mesa_id_raw.isdigit() else None
        try:
            num_comensales = int(comensales_raw)
        except ValueError:
            num_comensales = 0

        # Recoger cantidades seleccionadas (campos cant_<plato_id>)
        items: list[tuple[int, int]] = []
        for clave, valor in request.POST.items():
            if clave.startswith('cant_'):
                plato_id_str = clave[5:]
                if plato_id_str.isdigit():
                    try:
                        cant = int(valor or 0)
                    except ValueError:
                        cant = 0
                    if cant > 0:
                        items.append((int(plato_id_str), cant))

        if num_comensales <= 0:
            messages.error(request, 'El número de comensales debe ser al menos 1.')
        elif tipo == 'mesa' and mesa_id is None:
            messages.error(request, 'Debes seleccionar una mesa disponible.')
        elif not items:
            messages.error(request, 'Debes seleccionar al menos un plato con cantidad mayor a cero.')
        else:
            try:
                with transaction.atomic():
                    pedido_id = llamar_procedimiento(
                        SP_ABRIR_PEDIDO,
                        [request.usuario['id'], tipo, mesa_id, num_comensales, None],
                        con_retorno=True,
                    )
                    for plato_id, cantidad in items:
                        llamar_procedimiento(
                            SP_AGREGAR_ITEM_PEDIDO,
                            [pedido_id, plato_id, cantidad],
                        )
                messages.success(request, f'Pedido #{pedido_id} registrado correctamente.')
                return redirect('pedidos_detalle', pedido_id=pedido_id)
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))

    tipo_inicial = (request.GET.get('tipo') or 'mesa').strip().lower()
    if tipo_inicial not in ('mesa', 'llevar'):
        tipo_inicial = 'mesa'

    return render(
        request,
        'pedidos/nuevo.html',
        {
            'categorias': categorias,
            'platos': platos,
            'mesas_disponibles': mesas_disponibles,
            'tipo_inicial': tipo_inicial,
        },
    )


@roles_permitidos('administrador', 'mesero')
def detalle(request: HttpRequest, pedido_id: int) -> HttpResponse:
    """
    Detalle del pedido (11_pedido_detalle.png) con ítems e historial de estados.
    En estado 'pendiente' permite agregar, editar cantidad o eliminar ítems y cancelar.
    """
    pedido = get_object_or_404(
        Pedido.objects.select_related('mesa', 'usuario__persona'),
        id=pedido_id,
    )
    detalles = list(
        DetallePedido.objects.select_related('plato__categoria')
        .filter(pedido_id=pedido.id)
        .order_by('id')
    )
    historial = list(
        HistorialEstadoPedido.objects.select_related('usuario__persona', 'usuario__rol')
        .filter(pedido_id=pedido.id)
        .order_by('cambiado_en', 'id')
    )
    platos_activos = (
        Plato.objects.select_related('categoria')
        .filter(activo=True)
        .order_by('categoria_id', 'nombre')
    )

    items_vista = [
        {
            'id': d.id,
            'plato_id': d.plato_id,
            'plato_nombre': d.plato.nombre,
            'categoria_nombre': d.plato.categoria.nombre,
            'cantidad': d.cantidad,
            'precio_unitario': d.precio_unitario,
            'subtotal': d.cantidad * d.precio_unitario,
        }
        for d in detalles
    ]
    total_unidades = sum(d.cantidad for d in detalles)

    return render(
        request,
        'pedidos/detalle.html',
        {
            'pedido': pedido,
            'detalles': items_vista,
            'total_unidades': total_unidades,
            'historial': historial,
            'platos_activos': platos_activos,
            'es_pendiente': pedido.estado == 'pendiente',
            'puede_entregar': pedido.estado == 'listo',
        },
    )


@require_POST
@roles_permitidos('administrador', 'mesero')
def agregar_item(request: HttpRequest, pedido_id: int) -> HttpResponse:
    """Agrega un plato a un pedido pendiente usando sp_agregar_item_pedido."""
    pedido = get_object_or_404(Pedido, id=pedido_id)
    plato_id_raw = (request.POST.get('plato_id') or '').strip()
    cantidad_raw = (request.POST.get('cantidad') or '1').strip()

    if not plato_id_raw.isdigit() or not cantidad_raw.isdigit() or int(cantidad_raw) <= 0:
        messages.error(request, 'Selecciona un plato válido y una cantidad mayor a cero.')
        return redirect('pedidos_detalle', pedido_id=pedido.id)

    try:
        llamar_procedimiento(
            SP_AGREGAR_ITEM_PEDIDO,
            [pedido.id, int(plato_id_raw), int(cantidad_raw)],
        )
        messages.success(request, 'Plato agregado al pedido.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('pedidos_detalle', pedido_id=pedido.id)


@require_POST
@roles_permitidos('administrador', 'mesero')
def actualizar_cantidad_item(request: HttpRequest, pedido_id: int, detalle_id: int) -> HttpResponse:
    """Modifica la cantidad de un ítem existente (los triggers validan estado, stock y total)."""
    pedido = get_object_or_404(Pedido, id=pedido_id)
    cantidad_raw = (request.POST.get('cantidad') or '').strip()

    if not cantidad_raw.isdigit() or int(cantidad_raw) <= 0:
        messages.error(request, 'La cantidad debe ser un entero mayor a cero. Para quitar el plato usa Eliminar.')
        return redirect('pedidos_detalle', pedido_id=pedido.id)

    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    'UPDATE detalle_pedido SET cantidad = %s WHERE id = %s AND pedido_id = %s;',
                    [int(cantidad_raw), detalle_id, pedido.id],
                )
                if cursor.rowcount == 0:
                    messages.error(request, 'El ítem no pertenece a este pedido.')
                    return redirect('pedidos_detalle', pedido_id=pedido.id)
        messages.success(request, 'Cantidad actualizada y total recalculado en la base de datos.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('pedidos_detalle', pedido_id=pedido.id)


@require_POST
@roles_permitidos('administrador', 'mesero')
def eliminar_item(request: HttpRequest, pedido_id: int, detalle_id: int) -> HttpResponse:
    """Elimina un ítem de un pedido pendiente (los triggers validan estado y recalculan total)."""
    pedido = get_object_or_404(Pedido, id=pedido_id)

    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    'DELETE FROM detalle_pedido WHERE id = %s AND pedido_id = %s;',
                    [detalle_id, pedido.id],
                )
                if cursor.rowcount == 0:
                    messages.error(request, 'El ítem no pertenece a este pedido.')
                    return redirect('pedidos_detalle', pedido_id=pedido.id)
        messages.success(request, 'Ítem eliminado del pedido.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('pedidos_detalle', pedido_id=pedido.id)


@require_POST
@roles_permitidos('administrador', 'mesero')
def cancelar(request: HttpRequest, pedido_id: int) -> HttpResponse:
    """Cancela un pedido únicamente si está pendiente mediante sp_cancelar_pedido."""
    pedido = get_object_or_404(Pedido, id=pedido_id)

    if pedido.estado != 'pendiente':
        messages.error(
            request,
            f'El pedido #{pedido.id} está "{pedido.estado}" y solo puede cancelarse mientras esté pendiente.',
        )
        return redirect('pedidos_detalle', pedido_id=pedido.id)

    try:
        llamar_procedimiento(SP_CANCELAR_PEDIDO, [pedido.id, request.usuario['id']])
        messages.success(request, f'Pedido #{pedido.id} cancelado correctamente.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('pedidos_detalle', pedido_id=pedido.id)


@require_POST
@roles_permitidos('administrador', 'mesero')
def entregar(request: HttpRequest, pedido_id: int) -> HttpResponse:
    """Marca un pedido en estado 'listo' como 'entregado' con sp_avanzar_estado_pedido."""
    pedido = get_object_or_404(Pedido, id=pedido_id)
    if pedido.estado != 'listo':
        messages.error(
            request,
            f'Solo se pueden entregar pedidos en estado "listo" (actual: {pedido.estado}).',
        )
        return redirect('pedidos_detalle', pedido_id=pedido.id)

    try:
        llamar_procedimiento(SP_AVANZAR_ESTADO_PEDIDO, [pedido.id])
        messages.success(request, f'Pedido #{pedido.id} marcado como entregado.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('pedidos_detalle', pedido_id=pedido.id)


# ----------------------------------------------------------------------------
# VISTAS DE COCINA EN TIEMPO REAL (Administrador y Cocinero)
# ----------------------------------------------------------------------------

@roles_permitidos('administrador', 'cocinero')
def cocina(request: HttpRequest) -> HttpResponse:
    """Tablero Kanban de cocina (pendiente / en preparación / listo)."""
    datos = _construir_datos_cocina(request.usuario.get('rol', ''))
    return render(request, 'pedidos/cocina.html', datos)


@roles_permitidos('administrador', 'cocinero')
def cocina_json(request: HttpRequest) -> JsonResponse:
    """Endpoint JSON consumido cada 3 s por el tablero de cocina sin recargar."""
    try:
        datos = _construir_datos_cocina(request.usuario.get('rol', ''))
        return JsonResponse({'ok': True, **datos})
    except DatabaseError as exc:
        logger.error('Error al consultar cocina_json: %s', type(exc).__name__)
        return JsonResponse(
            {
                'ok': False,
                'codigo': 'error_bd',
                'error': extraer_mensaje_bd(exc),
            },
            status=500,
        )
    except Exception:
        logger.exception('Error inesperado en cocina_json')
        return JsonResponse(
            {
                'ok': False,
                'codigo': 'error_servidor',
                'error': 'Error interno del servidor al actualizar el tablero.',
            },
            status=500,
        )


@require_POST
@roles_permitidos('administrador', 'cocinero', 'mesero')
def avanzar_estado(request: HttpRequest, pedido_id: int) -> HttpResponse:
    """
    Avanza el estado del pedido llamando a sp_avanzar_estado_pedido,
    controlando los permisos por rol según la etapa del pedido:
    - cocinero/administrador: pendiente -> en_preparacion -> listo
    - mesero/administrador: listo -> entregado
    """
    pedido = Pedido.objects.filter(id=pedido_id).first()
    if pedido is None:
        if _es_ajax(request):
            return JsonResponse(
                {
                    'ok': False,
                    'codigo': 'no_encontrado',
                    'error': f'El pedido #{pedido_id} no existe o fue eliminado.',
                },
                status=404,
            )
        raise Http404(f'El pedido #{pedido_id} no existe.')

    rol = request.usuario.get('rol', '')

    if pedido.estado in ('pendiente', 'en_preparacion'):
        if rol not in ('administrador', 'cocinero'):
            if _es_ajax(request):
                return JsonResponse(
                    {
                        'ok': False,
                        'codigo': 'permiso_denegado',
                        'error': 'Solo cocina o administrador pueden avanzar este pedido.',
                    },
                    status=403,
                )
            return render(
                request,
                'nucleo/403.html',
                {'roles_requeridos': 'Administrador, Cocinero', 'ruta_inicio': '/panel/'},
                status=403,
            )
    elif pedido.estado == 'listo':
        if rol not in ('administrador', 'mesero'):
            if _es_ajax(request):
                return JsonResponse(
                    {
                        'ok': False,
                        'codigo': 'permiso_denegado',
                        'error': 'Solo mesero o administrador pueden marcar un pedido como entregado.',
                    },
                    status=403,
                )
            return render(
                request,
                'nucleo/403.html',
                {'roles_requeridos': 'Administrador, Mesero', 'ruta_inicio': '/panel/'},
                status=403,
            )
    else:
        msg = f'El pedido #{pedido.id} está "{pedido.estado}" y no tiene un siguiente estado.'
        if _es_ajax(request):
            return JsonResponse(
                {'ok': False, 'codigo': 'transicion_invalida', 'error': msg},
                status=400,
            )
        messages.error(request, msg)
        return redirect('cocina_tablero')

    try:
        llamar_procedimiento(SP_AVANZAR_ESTADO_PEDIDO, [pedido.id])
        pedido.refresh_from_db()
        if _es_ajax(request):
            return JsonResponse({
                'ok': True,
                'pedido_id': pedido.id,
                'nuevo_estado': pedido.estado,
                'mensaje': f'Pedido #{pedido.id} avanzado a {pedido.estado}.',
            })
        messages.success(request, f'Pedido #{pedido.id} avanzado a "{pedido.estado}".')
    except DatabaseError as exc:
        msg_bd = extraer_mensaje_bd(exc)
        msg_lower = msg_bd.lower()
        codigo_err = (
            'stock_insuficiente'
            if ('stock' in msg_lower or 'insuficiente' in msg_lower or 'ingrediente' in msg_lower)
            else 'transicion_invalida'
        )
        if _es_ajax(request):
            return JsonResponse(
                {'ok': False, 'codigo': codigo_err, 'error': msg_bd},
                status=400,
            )
        messages.error(request, msg_bd)
    except Exception:
        logger.exception('Error inesperado al avanzar pedido #%s', pedido.id)
        msg_srv = 'Error interno del servidor al actualizar el estado del pedido.'
        if _es_ajax(request):
            return JsonResponse(
                {'ok': False, 'codigo': 'error_servidor', 'error': msg_srv},
                status=500,
            )
        messages.error(request, msg_srv)

    return redirect('cocina_tablero')
