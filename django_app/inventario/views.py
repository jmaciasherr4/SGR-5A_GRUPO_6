"""
Vistas del módulo Inventario y Cierre Diario (Pantalla 14, solo administrador):
- Existencias reales con fn_nivel_stock, vw_stock_critico y último movimiento
- Lista sugerida de compras con cur_ingredientes_criticos()
- Proyección de autonomía con cur_proyeccion_stock(dias_proyeccion_stock)
- Reposición exclusiva mediante CALL sp_reponer_ingrediente(ingrediente_id, cantidad, usuario_id)
- Cierre diario de caja mediante CALL sp_cierre_diario(fecha)
"""

import logging

from django.contrib import messages
from django.db import DatabaseError, connection
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from inventario.forms import CierreDiarioForm, ReponerIngredienteForm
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


@roles_permitidos('administrador')
def index(request: HttpRequest) -> HttpResponse:
    """Listado de inventario, alertas críticas, proyección, reposición y cierre diario."""
    busqueda = (request.GET.get('q') or '').strip()
    filtro_nivel = (request.GET.get('nivel') or '').strip().lower()
    ing_preseleccionado = (request.GET.get('ingrediente_id') or '').strip()
    dias_proyeccion = _obtener_dias_proyeccion()

    # Consultar ingredientes con nivel calculado por fn_nivel_stock y última fecha de movimiento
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

    # Contadores reales
    total_ingredientes = len(todos_ingredientes)
    conteo_normales = sum(1 for item in todos_ingredientes if item['nivel'] == 'normal')
    stock_critico_vista = consultar_vista(VW_STOCK_CRITICO)
    conteo_en_riesgo = len(stock_critico_vista)
    alertas_pendientes = list(
        AlertaStock.objects.select_related('ingrediente')
        .filter(atendida=False)
        .order_by('-generada_en')
    )

    # Filtrar listado para tabla
    ingredientes_filtrados = []
    for item in todos_ingredientes:
        if busqueda and busqueda.lower() not in item['nombre'].lower():
            continue
        if filtro_nivel == 'en_riesgo' and item['nivel'] == 'normal':
            continue
        if filtro_nivel in ('agotado', 'crítico', 'bajo', 'normal') and item['nivel'] != filtro_nivel:
            continue
        ingredientes_filtrados.append(item)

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
            'ingredientes': ingredientes_filtrados,
            'stock_critico_vista': stock_critico_vista,
            'alertas_pendientes': alertas_pendientes,
            'lista_compras': lista_compras,
            'proyeccion': proyeccion,
            'dias_proyeccion': dias_proyeccion,
            'cierres_recientes': cierres_recientes,
            'busqueda': busqueda,
            'filtro_nivel': filtro_nivel,
            'resumen': {
                'total': total_ingredientes,
                'normales': conteo_normales,
                'en_riesgo': conteo_en_riesgo,
                'alertas': len(alertas_pendientes),
            },
            'reponer_form': ReponerIngredienteForm(initial=initial_rep),
            'cierre_form': CierreDiarioForm(initial={'fecha': timezone.localdate()}),
        },
    )


@roles_permitidos('administrador')
def detalle(request: HttpRequest, ingrediente_id: int) -> HttpResponse:
    """Detalle del ingrediente con stock, alertas, recetas e historial real de movimientos."""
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
            'reponer_form': ReponerIngredienteForm(initial={'ingrediente_id': str(ingrediente.id)}),
        },
    )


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
