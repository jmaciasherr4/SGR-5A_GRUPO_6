"""
Vistas del módulo Inventario y Cierre Diario (Pantalla 14, solo administrador):
- Existencias reales con fn_nivel_stock, vw_stock_critico y último movimiento
- Lista sugerida de compras con cur_ingredientes_criticos()
- Proyección de autonomía con cur_proyeccion_stock(dias_proyeccion_stock)
- Reposición exclusiva mediante CALL sp_reponer_ingrediente(ingrediente_id, cantidad, usuario_id)
- Cierre diario de caja mediante CALL sp_cierre_diario(fecha)
"""

import logging
from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from inventario.forms import (
    CierreDiarioForm,
    IngredienteCrearForm,
    IngredienteEditarForm,
    ReponerIngredienteForm,
)
from nucleo.configuracion import obtener_config
from nucleo.db import (
    CUR_INGREDIENTES_CRITICOS,
    CUR_PROYECCION_STOCK,
    FN_NIVEL_STOCK,
    SP_CIERRE_DIARIO,
    SP_REPONER_INGREDIENTE,
    VW_STOCK_CRITICO,
    consultar_vista,
    extraer_mensaje_bd,
    llamar_funcion,
    llamar_procedimiento,
)
from nucleo.decoradores import roles_permitidos
from nucleo.models import AlertaStock, CierreDiario, Ingrediente, MovimientoInventario, PlatoIngrediente

logger = logging.getLogger(__name__)


def _obtener_dias_proyeccion() -> int:
    config = obtener_config()
    try:
        dias = int(config.get('dias_proyeccion_stock', 14))
        return dias if dias > 0 else 14
    except (ValueError, TypeError):
        return 14


def _unidades_existentes() -> list[str]:
    existentes = list(Ingrediente.objects.values_list('unidad', flat=True).distinct().order_by('unidad'))
    for u in ('kg', 'g', 'lb', 'l', 'ml', 'unidad'):
        if u not in existentes:
            existentes.append(u)
    return existentes


@roles_permitidos('administrador')
def index(request: HttpRequest) -> HttpResponse:
    """Listado paginado de inventario, creación de ingredientes, alertas, reposición y cierre diario."""
    busqueda = (request.GET.get('q') or '').strip()
    filtro_nivel = (request.GET.get('nivel') or '').strip().lower()
    if filtro_nivel == 'critico':
        filtro_nivel = 'crítico'
    ing_preseleccionado = (request.GET.get('ingrediente_id') or '').strip()
    dias_proyeccion = _obtener_dias_proyeccion()

    with connection.cursor() as cursor:
        cursor.execute(
            '''
            SELECT i.id,
                   i.nombre,
                   i.unidad,
                   i.stock_actual,
                   i.stock_minimo,
                   fn_nivel_stock(i.id) AS nivel,
                   (
                       SELECT MAX(m.fecha)
                       FROM movimiento_inventario m
                       WHERE m.ingrediente_id = i.id
                   ) AS ultima_actualizacion
            FROM ingrediente i
            ORDER BY i.nombre;
            '''
        )
        columnas = [col[0] for col in cursor.description]
        todos_ingredientes = [dict(zip(columnas, fila)) for fila in cursor.fetchall()]

    total_ingredientes = len(todos_ingredientes)
    conteo_normales = sum(1 for item in todos_ingredientes if item['nivel'] == 'normal')
    stock_critico_vista = consultar_vista(VW_STOCK_CRITICO)
    conteo_en_riesgo = len(stock_critico_vista)
    alertas_pendientes = list(
        AlertaStock.objects.select_related('ingrediente')
        .filter(atendida=False)
        .order_by('-generada_en')
    )

    ingredientes_filtrados = []
    for item in todos_ingredientes:
        if busqueda and busqueda.lower() not in item['nombre'].lower():
            continue
        if filtro_nivel == 'en_riesgo' and item['nivel'] == 'normal':
            continue
        if filtro_nivel in ('agotado', 'crítico', 'bajo', 'normal') and item['nivel'] != filtro_nivel:
            continue
        ingredientes_filtrados.append(item)

    paginador = Paginator(ingredientes_filtrados, 20)
    page_obj = paginador.get_page(request.GET.get('page'))

    lista_compras = llamar_funcion(CUR_INGREDIENTES_CRITICOS, retorna_tabla=True)
    proyeccion = llamar_funcion(CUR_PROYECCION_STOCK, [dias_proyeccion], retorna_tabla=True)
    cierres_recientes = list(CierreDiario.objects.all().order_by('-fecha')[:10])

    initial_rep = {}
    if ing_preseleccionado.isdigit():
        initial_rep['ingrediente_id'] = ing_preseleccionado

    return render(
        request,
        'inventario/index.html',
        {
            'ingredientes': list(page_obj.object_list),
            'page_obj': page_obj,
            'total_filtrados': len(ingredientes_filtrados),
            'stock_critico_vista': stock_critico_vista,
            'alertas_pendientes': alertas_pendientes,
            'lista_compras': lista_compras,
            'proyeccion': proyeccion,
            'dias_proyeccion': dias_proyeccion,
            'cierres_recientes': cierres_recientes,
            'busqueda': busqueda,
            'filtro_nivel': filtro_nivel,
            'unidades_sugeridas': _unidades_existentes(),
            'resumen': {
                'total': total_ingredientes,
                'normales': conteo_normales,
                'en_riesgo': conteo_en_riesgo,
                'alertas': len(alertas_pendientes),
            },
            'crear_form': IngredienteCrearForm(),
            'reponer_form': ReponerIngredienteForm(initial=initial_rep),
            'cierre_form': CierreDiarioForm(initial={'fecha': timezone.localdate()}),
        },
    )


@roles_permitidos('administrador')
def detalle(request: HttpRequest, ingrediente_id: int) -> HttpResponse:
    """Detalle del ingrediente con edición de datos maestros, eliminación, movimientos y recetas."""
    ingrediente = get_object_or_404(Ingrediente, id=ingrediente_id)
    nivel = llamar_funcion(FN_NIVEL_STOCK, [ingrediente.id]) or 'normal'

    movimientos = list(
        MovimientoInventario.objects.select_related('usuario__persona')
        .filter(ingrediente_id=ingrediente.id)
        .order_by('-fecha', '-id')[:100]
    )
    alertas = list(
        AlertaStock.objects.filter(ingrediente_id=ingrediente.id)
        .order_by('-generada_en')[:20]
    )
    recetas = list(
        PlatoIngrediente.objects.select_related('plato')
        .filter(ingrediente_id=ingrediente.id)
        .order_by('plato__nombre')
    )

    dias_proyeccion = _obtener_dias_proyeccion()
    proyeccion_lista = llamar_funcion(CUR_PROYECCION_STOCK, [dias_proyeccion], retorna_tabla=True)
    proyeccion_ing = next(
        (p for p in proyeccion_lista if p['ingrediente'] == ingrediente.nombre),
        None,
    )

    editar_form = IngredienteEditarForm(
        initial={
            'nombre': ingrediente.nombre,
            'unidad': ingrediente.unidad,
            'stock_minimo': ingrediente.stock_minimo,
        },
        ingrediente_id=ingrediente.id,
    )

    return render(
        request,
        'inventario/detalle.html',
        {
            'ingrediente': ingrediente,
            'nivel': nivel,
            'movimientos': movimientos,
            'alertas': alertas,
            'recetas': recetas,
            'proyeccion': proyeccion_ing,
            'dias_proyeccion': dias_proyeccion,
            'unidades_sugeridas': _unidades_existentes(),
            'editar_form': editar_form,
            'reponer_form': ReponerIngredienteForm(initial={'ingrediente_id': str(ingrediente.id)}),
        },
    )


@require_POST
@roles_permitidos('administrador')
def ingrediente_crear(request: HttpRequest) -> HttpResponse:
    """
    Crea un ingrediente con stock cero y, si se indica stock inicial,
    registra la entrada mediante CALL sp_reponer_ingrediente.
    """
    form = IngredienteCrearForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        stock_ini = d['stock_inicial']
        try:
            with transaction.atomic():
                ing = Ingrediente.objects.create(
                    nombre=d['nombre'],
                    unidad=d['unidad'],
                    stock_actual=Decimal('0.00'),
                    stock_minimo=d['stock_minimo'],
                )
                if stock_ini > Decimal('0.00'):
                    llamar_procedimiento(
                        SP_REPONER_INGREDIENTE,
                        [ing.id, stock_ini, request.usuario['id']],
                    )
            messages.success(
                request,
                f"Ingrediente «{ing.nombre}» registrado"
                + (f" con reposición inicial de {stock_ini} {ing.unidad}." if stock_ini > 0 else '.'),
            )
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)

    return redirect('inventario_lista')


@require_POST
@roles_permitidos('administrador')
def ingrediente_editar(request: HttpRequest, ingrediente_id: int) -> HttpResponse:
    """Edita nombre, unidad y stock mínimo sin modificar directamente stock_actual."""
    ingrediente = get_object_or_404(Ingrediente, id=ingrediente_id)
    form = IngredienteEditarForm(request.POST, ingrediente_id=ingrediente.id)
    if form.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                ingrediente.nombre = d['nombre']
                ingrediente.unidad = d['unidad']
                ingrediente.stock_minimo = d['stock_minimo']
                ingrediente.save(update_fields=['nombre', 'unidad', 'stock_minimo'])
            messages.success(request, f'Ingrediente «{ingrediente.nombre}» actualizado correctamente.')
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)

    return redirect('inventario_detalle', ingrediente_id=ingrediente.id)


@require_POST
@roles_permitidos('administrador')
def ingrediente_eliminar(request: HttpRequest, ingrediente_id: int) -> HttpResponse:
    """Elimina un ingrediente únicamente si no tiene recetas, movimientos ni alertas asociadas."""
    ingrediente = get_object_or_404(Ingrediente, id=ingrediente_id)
    nombre = ingrediente.nombre
    volver_detalle = (request.POST.get('volver_detalle') or '').strip() == '1'

    tiene_recetas = PlatoIngrediente.objects.filter(ingrediente_id=ingrediente.id).exists()
    tiene_movs = MovimientoInventario.objects.filter(ingrediente_id=ingrediente.id).exists()
    tiene_alertas = AlertaStock.objects.filter(ingrediente_id=ingrediente.id).exists()

    if tiene_recetas or tiene_movs or tiene_alertas:
        motivos = []
        if tiene_recetas:
            motivos.append('recetas de platos')
        if tiene_movs:
            motivos.append('movimientos de inventario')
        if tiene_alertas:
            motivos.append('alertas registradas')
        messages.warning(
            request,
            f'No se puede eliminar «{nombre}» porque está vinculado a ' + ', '.join(motivos) + '.',
        )
        return redirect('inventario_detalle', ingrediente_id=ingrediente.id) if volver_detalle else redirect('inventario_lista')

    try:
        with transaction.atomic():
            ingrediente.delete()
        messages.success(request, f'Ingrediente «{nombre}» eliminado correctamente.')
        return redirect('inventario_lista')
    except IntegrityError:
        messages.warning(
            request,
            f'No se puede eliminar «{nombre}» porque tiene registros relacionados en la base de datos.',
        )
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('inventario_detalle', ingrediente_id=ingrediente.id) if volver_detalle else redirect('inventario_lista')


@require_POST
@roles_permitidos('administrador')
def reponer(request: HttpRequest) -> HttpResponse:
    """Registra una entrada de inventario exclusivamente vía CALL sp_reponer_ingrediente."""
    form = ReponerIngredienteForm(request.POST)
    destino_detalle = (request.POST.get('volver_detalle') or '').strip() == '1'

    if form.is_valid():
        ing_id = form.cleaned_data['ingrediente_id']
        cantidad = form.cleaned_data['cantidad']
        try:
            llamar_procedimiento(
                SP_REPONER_INGREDIENTE,
                [ing_id, cantidad, request.usuario['id']],
            )
            ing = Ingrediente.objects.get(id=ing_id)
            messages.success(
                request,
                f'Reposición registrada: +{cantidad} {ing.unidad} de {ing.nombre}. Nuevo stock: {ing.stock_actual} {ing.unidad}.',
            )
            if destino_detalle:
                return redirect('inventario_detalle', ingrediente_id=ing_id)
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
            if destino_detalle:
                return redirect('inventario_detalle', ingrediente_id=ing_id)
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)

    return redirect('inventario_lista')


@require_POST
@roles_permitidos('administrador')
def cierre_diario(request: HttpRequest) -> HttpResponse:
    """Ejecuta el cierre diario de caja llamando a CALL sp_cierre_diario(fecha)."""
    form = CierreDiarioForm(request.POST)
    if form.is_valid():
        fecha = form.cleaned_data['fecha']
        try:
            llamar_procedimiento(SP_CIERRE_DIARIO, [fecha])
            cierre = CierreDiario.objects.filter(fecha=fecha).first()
            if cierre is not None:
                messages.success(
                    request,
                    f'Cierre diario del {fecha.strftime("%d/%m/%Y")} generado: {cierre.total_pedidos} facturas, total ${cierre.total_ventas:.2f}.',
                )
            else:
                messages.success(request, f'Cierre diario del {fecha.strftime("%d/%m/%Y")} procesado.')
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)

    return redirect('inventario_lista')
