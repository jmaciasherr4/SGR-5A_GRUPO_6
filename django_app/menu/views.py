"""
Vistas del módulo Menú y Categorías (RF-08):
- Consulta filtrable por categoría y búsqueda (administrador, mesero, cocinero)
- CRUD de platos, categorías y baja lógica (solo administrador)
- Captura de FK RESTRICT al eliminar ofreciendo desactivar
"""

import logging
import unicodedata

from django.contrib import messages
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from menu.forms import CategoriaForm, PlatoForm
from nucleo.db import extraer_mensaje_bd
from nucleo.decoradores import roles_permitidos
from nucleo.models import CategoriaMenu, Ingrediente, Plato, PlatoIngrediente

logger = logging.getLogger(__name__)

# Mapeo opcional de platos base a ilustraciones estáticas reutilizadas del prototipo
_IMAGENES_PLATOS: list[tuple[str, str]] = [
    ('seco de pollo', 'img/dishes/seco-de-pollo.png'),
    ('encebollado mixto', 'img/dishes/encebollado-mixto.png'),
    ('churrasco ecuatoriano', 'img/dishes/churrasco-ecuatoriano.png'),
    ('guatita tradicional', 'img/dishes/guatita-tradicional.png'),
    ('pargo frito entero', 'img/dishes/pargo-frito-entero.png'),
    ('jugo natural de mora', 'img/dishes/jugo-mora.png'),
    ('limonada imperial', 'img/dishes/limonada-imperial.png'),
    ('cerveza nacional', 'img/dishes/cerveza-nacional.png'),
    ('ceviche de camaron', 'img/dishes/ceviche-camaron.png'),
]


def _normalizar(texto: str) -> str:
    nfkd = unicodedata.normalize('NFKD', (texto or '').lower().strip())
    return ''.join(c for c in nfkd if not unicodedata.combining(c))


def _resolver_imagen_plato(nombre: str) -> str:
    norm = _normalizar(nombre)
    for clave, ruta in _IMAGENES_PLATOS:
        if clave in norm:
            return ruta
    return ''


@roles_permitidos('administrador', 'mesero', 'cocinero')
def index(request: HttpRequest) -> HttpResponse:
    """Catálogo de platos con filtro por categoría, búsqueda y disponibilidad."""
    es_admin = request.usuario.get('rol') == 'administrador'
    busqueda = (request.GET.get('q') or '').strip()
    cat_id_raw = (request.GET.get('categoria') or '').strip()
    mostrar_inactivos = request.GET.get('inactivos') == '1' if es_admin else False

    categorias = list(CategoriaMenu.objects.all().order_by('id'))
    categoria_actual = int(cat_id_raw) if cat_id_raw.isdigit() else None

    qs = Plato.objects.select_related('categoria').order_by('categoria_id', 'nombre')
    if not es_admin or not mostrar_inactivos:
        qs = qs.filter(activo=True)
    if categoria_actual is not None:
        qs = qs.filter(categoria_id=categoria_actual)
    if busqueda:
        qs = qs.filter(Q(nombre__icontains=busqueda) | Q(descripcion__icontains=busqueda))

    platos = [
        {
            'id': p.id,
            'nombre': p.nombre,
            'descripcion': p.descripcion or '',
            'precio': p.precio,
            'activo': p.activo,
            'categoria_id': p.categoria_id,
            'categoria_nombre': p.categoria.nombre,
            'imagen_static': _resolver_imagen_plato(p.nombre),
        }
        for p in qs
    ]

    total_activos = Plato.objects.filter(activo=True).count()
    return render(
        request,
        'menu/index.html',
        {
            'platos': platos,
            'categorias': categorias,
            'categoria_actual': categoria_actual,
            'busqueda': busqueda,
            'mostrar_inactivos': mostrar_inactivos,
            'total_activos': total_activos,
            'es_admin': es_admin,
        },
    )


@roles_permitidos('administrador')
def crear_plato(request: HttpRequest) -> HttpResponse:
    """Registra un plato nuevo validando precio > 0."""
    if request.method == 'POST':
        form = PlatoForm(request.POST)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                with transaction.atomic():
                    plato = Plato.objects.create(
                        categoria=datos['categoria'],
                        nombre=datos['nombre'],
                        descripcion=datos['descripcion'] or None,
                        precio=datos['precio'],
                        activo=bool(datos['activo']),
                    )
                messages.success(request, f'Plato "{plato.nombre}" creado correctamente (${plato.precio:.2f}).')
                return redirect('menu_lista')
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))
    else:
        form = PlatoForm(initial={'activo': True})

    return render(request, 'menu/formulario.html', {'form': form, 'es_edicion': False})


@roles_permitidos('administrador')
def editar_plato(request: HttpRequest, plato_id: int) -> HttpResponse:
    """Edita los datos, precio y receta (plato_ingrediente) de un plato existente."""
    plato = get_object_or_404(Plato.objects.select_related('categoria'), id=plato_id)

    if request.method == 'POST':
        form = PlatoForm(request.POST)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                with transaction.atomic():
                    plato.categoria = datos['categoria']
                    plato.nombre = datos['nombre']
                    plato.descripcion = datos['descripcion'] or None
                    plato.precio = datos['precio']
                    plato.activo = bool(datos['activo'])
                    plato.save(update_fields=['categoria', 'nombre', 'descripcion', 'precio', 'activo'])
                messages.success(request, f'Plato "{plato.nombre}" actualizado correctamente.')
                return redirect('menu_lista')
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))
    else:
        form = PlatoForm(initial={
            'categoria': plato.categoria_id,
            'nombre': plato.nombre,
            'descripcion': plato.descripcion or '',
            'precio': plato.precio,
            'activo': plato.activo,
        })

    receta_items = list(
        PlatoIngrediente.objects.select_related('ingrediente')
        .filter(plato_id=plato.id)
        .order_by('ingrediente__nombre')
    )
    ingredientes_disponibles = list(Ingrediente.objects.all().order_by('nombre'))

    return render(
        request,
        'menu/formulario.html',
        {
            'form': form,
            'plato': plato,
            'es_edicion': True,
            'receta_items': receta_items,
            'ingredientes_disponibles': ingredientes_disponibles,
        },
    )


@require_POST
@roles_permitidos('administrador')
def receta_plato_guardar(request: HttpRequest, plato_id: int) -> HttpResponse:
    """Agrega o actualiza un ingrediente en la receta del plato (plato_ingrediente)."""
    from decimal import Decimal, InvalidOperation

    plato = get_object_or_404(Plato, id=plato_id)
    ing_id_raw = (request.POST.get('ingrediente_id') or '').strip()
    ing_nombre = (request.POST.get('ingrediente_nombre') or '').strip()
    cant_raw = (request.POST.get('cantidad_por_plato') or '').strip()

    ingrediente = None
    if ing_id_raw.isdigit():
        ingrediente = Ingrediente.objects.filter(id=int(ing_id_raw)).first()
    if ingrediente is None and ing_nombre:
        ingrediente = Ingrediente.objects.filter(nombre__iexact=ing_nombre).first()

    try:
        cantidad = Decimal(cant_raw)
    except (InvalidOperation, ValueError):
        cantidad = Decimal('0')

    if ingrediente is None:
        messages.error(request, 'Selecciona un ingrediente válido para la receta.')
    elif cantidad <= 0:
        messages.error(request, 'La cantidad por plato debe ser mayor que cero.')
    else:
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        '''
                        INSERT INTO plato_ingrediente (plato_id, ingrediente_id, cantidad_por_plato)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (plato_id, ingrediente_id)
                        DO UPDATE SET cantidad_por_plato = EXCLUDED.cantidad_por_plato;
                        ''',
                        [plato.id, ingrediente.id, cantidad],
                    )
            messages.success(request, f'Ingrediente «{ingrediente.nombre}» guardado en la receta.')
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))

    return redirect('menu_editar', plato_id=plato.id)


@require_POST
@roles_permitidos('administrador')
def receta_plato_eliminar(request: HttpRequest, plato_id: int, ingrediente_id: int) -> HttpResponse:
    """Retira un ingrediente de la receta del plato."""
    plato = get_object_or_404(Plato, id=plato_id)
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    'DELETE FROM plato_ingrediente WHERE plato_id = %s AND ingrediente_id = %s;',
                    [plato.id, ingrediente_id],
                )
        messages.success(request, 'Ingrediente retirado de la receta.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))
    return redirect('menu_editar', plato_id=plato.id)


@require_POST
@roles_permitidos('administrador')
def cambiar_estado_plato(request: HttpRequest, plato_id: int) -> HttpResponse:
    """Activa o desactiva (baja lógica) un plato sin perder su historial."""
    plato = get_object_or_404(Plato, id=plato_id)
    try:
        with transaction.atomic():
            plato.activo = not plato.activo
            plato.save(update_fields=['activo'])
        estado_texto = 'activado' if plato.activo else 'desactivado'
        messages.success(
            request,
            f'Plato "{plato.nombre}" {estado_texto}. '
            + ('Ya aparece disponible para nuevos pedidos.' if plato.activo else 'No aparecerá al crear nuevos pedidos, pero se conserva en el historial.'),
        )
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    destino = '/menu/?inactivos=1' if not plato.activo else '/menu/'
    return redirect(destino)


@require_POST
@roles_permitidos('administrador')
def eliminar_plato(request: HttpRequest, plato_id: int) -> HttpResponse:
    """Elimina un plato solo si no tiene pedidos ni recetas; de lo contrario sugiere desactivar."""
    plato = get_object_or_404(Plato, id=plato_id)
    nombre = plato.nombre
    try:
        with transaction.atomic():
            plato.delete()
        messages.success(request, f'Plato "{nombre}" eliminado correctamente.')
    except IntegrityError:
        messages.warning(
            request,
            f'No se puede eliminar "{nombre}" porque figura en pedidos históricos o recetas. '
            'Para ocultarlo de nuevos pedidos, utiliza el botón «Desactivar».',
        )
    except DatabaseError as exc:
        logger.error('Error al eliminar plato %s: %s', plato_id, type(exc).__name__)
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('menu_lista')


@roles_permitidos('administrador')
def categorias(request: HttpRequest) -> HttpResponse:
    """Listado y creación rápida de categorías del menú (08_categorias_menu.png)."""
    if request.method == 'POST':
        form = CategoriaForm(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    cat = CategoriaMenu.objects.create(nombre=form.cleaned_data['nombre'])
                messages.success(request, f'Categoría "{cat.nombre}" creada correctamente.')
                return redirect('menu_categorias')
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))
    else:
        form = CategoriaForm()

    lista_categorias = (
        CategoriaMenu.objects.annotate(total_platos=Count('plato'))
        .order_by('id')
    )
    return render(
        request,
        'menu/categorias.html',
        {
            'categorias': lista_categorias,
            'form': form,
        },
    )


@require_POST
@roles_permitidos('administrador')
def editar_categoria(request: HttpRequest, categoria_id: int) -> HttpResponse:
    """Renombra una categoría existente."""
    cat = get_object_or_404(CategoriaMenu, id=categoria_id)
    form = CategoriaForm(request.POST, categoria_id=cat.id)
    if form.is_valid():
        try:
            with transaction.atomic():
                cat.nombre = form.cleaned_data['nombre']
                cat.save(update_fields=['nombre'])
            messages.success(request, f'Categoría actualizada a "{cat.nombre}".')
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for err_list in form.errors.values():
            for err in err_list:
                messages.error(request, err)
    return redirect('menu_categorias')


@require_POST
@roles_permitidos('administrador')
def eliminar_categoria(request: HttpRequest, categoria_id: int) -> HttpResponse:
    """Elimina una categoría solo si no tiene platos vinculados."""
    cat = get_object_or_404(CategoriaMenu, id=categoria_id)
    nombre = cat.nombre
    try:
        with transaction.atomic():
            cat.delete()
        messages.success(request, f'Categoría "{nombre}" eliminada.')
    except IntegrityError:
        messages.warning(
            request,
            f'No se puede eliminar la categoría "{nombre}" porque tiene platos asignados.',
        )
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))
    return redirect('menu_categorias')
