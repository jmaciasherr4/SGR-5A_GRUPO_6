"""
Vistas del módulo Administración y Configuración (Pantallas 9, 10 y 16, solo administrador):
- Configuración dinámica por grupos: general, landing, contacto, apariencia y parámetros
- Subida segura de imágenes (PNG/JPG/WEBP <= 2 MB validada con Pillow, nombre UUID)
- Gestión de tarjetas de módulos de la landing (landing_modulo)
- Catálogos de administración: ingredientes, recetas (plato_ingrediente) y días especiales
"""

import logging
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

from PIL import Image
from django.conf import settings
from django.contrib import messages
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from administracion.forms import (
    COLOR_HEX_RE,
    FORMATOS_IMAGEN_PERMITIDOS,
    ConfigImagenUploadForm,
    DiaEspecialForm,
    IngredienteForm,
    LandingModuloForm,
    RecetaItemForm,
)
from nucleo.configuracion import (
    ICONOS_BI_CATALOGO,
    invalidar_cache_config,
)
from nucleo.db import extraer_mensaje_bd
from nucleo.decoradores import roles_permitidos
from nucleo.models import Configuracion, DiaEspecial, Ingrediente, LandingModulo, PlatoIngrediente

logger = logging.getLogger(__name__)

GRUPOS_CONFIG = [
    ('general', 'General', 'bi-sliders'),
    ('landing', 'Landing', 'bi-window'),
    ('contacto', 'Contacto', 'bi-geo-alt'),
    ('apariencia', 'Apariencia', 'bi-palette'),
    ('parametros', 'Parámetros', 'bi-calculator'),
]
_GRUPOS_VALIDOS = {g[0] for g in GRUPOS_CONFIG}


def _ruta_archivo_config_segura(valor_relativo: str) -> Path | None:
    """Devuelve la ruta en MEDIA_ROOT solo si pertenece de forma segura a config/."""
    limpio = (valor_relativo or '').strip().replace('\\', '/').lstrip('/')
    if not limpio.startswith('config/') or '..' in limpio:
        return None
    raiz = Path(settings.MEDIA_ROOT).resolve()
    destino = (raiz / limpio).resolve()
    try:
        destino.relative_to(raiz / 'config')
    except ValueError:
        return None
    return destino


def _eliminar_imagen_anterior(valor_relativo: str) -> None:
    ruta = _ruta_archivo_config_segura(valor_relativo)
    if ruta is not None and ruta.is_file():
        try:
            ruta.unlink()
        except OSError as exc:
            logger.warning('No se pudo borrar imagen anterior %s: %s', ruta.name, exc)


def _guardar_imagen_config(archivo_subido) -> str:
    """Guarda la imagen validada en MEDIA_ROOT/config/<uuid>.<ext> y retorna la ruta relativa."""
    archivo_subido.seek(0)
    with Image.open(archivo_subido) as img:
        formato = (img.format or '').upper()
    ext = FORMATOS_IMAGEN_PERMITIDOS.get(formato, '.png')

    carpeta_destino = Path(settings.MEDIA_ROOT) / 'config'
    carpeta_destino.mkdir(parents=True, exist_ok=True)

    nombre_archivo = f'{uuid.uuid4().hex}{ext}'
    ruta_final = carpeta_destino / nombre_archivo

    archivo_subido.seek(0)
    with ruta_final.open('wb') as out:
        for chunk in archivo_subido.chunks():
            out.write(chunk)

    return f'config/{nombre_archivo}'


def _validar_numero_parametro(clave: str, texto: str) -> tuple[bool, str, str]:
    limpio = (texto or '').strip().replace(',', '.')
    try:
        val = Decimal(limpio)
    except (InvalidOperation, ValueError):
        return False, limpio, 'Debe ser un valor numérico válido.'

    if clave == 'iva_porcentaje':
        if val < Decimal('0') or val > Decimal('100'):
            return False, limpio, 'El IVA (%) debe estar entre 0 y 100.'
        return True, f'{val.normalize():f}', ''

    if clave in ('minutos_alerta_pedido', 'dias_proyeccion_stock'):
        if val != val.to_integral_value() or val <= 0 or val > Decimal('365'):
            return False, limpio, 'Debe ser un número entero entre 1 y 365.'
        return True, str(int(val)), ''

    if clave == 'minutos_tolerancia_reserva':
        if val != val.to_integral_value() or val < 0 or val > Decimal('180'):
            return False, limpio, 'Debe ser un entero entre 0 y 180 minutos.'
        return True, str(int(val)), ''

    if clave == 'refresco_cocina_segundos':
        if val != val.to_integral_value() or val < Decimal('3') or val > Decimal('300'):
            return False, limpio, 'Debe ser un entero entre 3 y 300 segundos.'
        return True, str(int(val)), ''

    if clave == 'refresco_panel_segundos':
        if val != val.to_integral_value() or val < Decimal('5') or val > Decimal('600'):
            return False, limpio, 'Debe ser un entero entre 5 y 600 segundos.'
        return True, str(int(val)), ''

    if val < 0:
        return False, limpio, 'El número no puede ser negativo.'
    return True, limpio, ''


@roles_permitidos('administrador')
def configuracion_sistema(request: HttpRequest) -> HttpResponse:
    """
    Pantalla principal de Configuración del sistema (grupos + tarjetas de landing).
    Genera los controles dinámicamente desde la tabla configuracion.
    """
    tab = (request.GET.get('tab') or request.POST.get('grupo') or 'general').strip().lower()
    if tab not in _GRUPOS_VALIDOS and tab != 'modulos':
        tab = 'general'

    if request.method == 'POST' and tab in _GRUPOS_VALIDOS:
        filas_grupo = list(
            Configuracion.objects.filter(grupo=tab)
            .exclude(clave='zonas_mesas_catalogo')
            .order_by('orden', 'clave')
        )
        errores: list[str] = []
        actualizaciones: list[tuple[Configuracion, str, str | None]] = []

        for fila in filas_grupo:
            campo = f'cfg_{fila.clave}'
            tipo = fila.tipo

            if tipo == 'imagen':
                quitar = request.POST.get(f'quitar_{fila.clave}') == '1'
                archivo = request.FILES.get(campo)
                if archivo is not None:
                    form_img = ConfigImagenUploadForm(files={'archivo': archivo})
                    if not form_img.is_valid():
                        err_msg = form_img.errors.get('archivo', ['Imagen inválida.'])[0]
                        errores.append(f'{fila.etiqueta}: {err_msg}')
                    else:
                        nueva_rel = _guardar_imagen_config(form_img.cleaned_data['archivo'])
                        actualizaciones.append((fila, nueva_rel, fila.valor))
                elif quitar and fila.valor:
                    actualizaciones.append((fila, '', fila.valor))
            elif tipo == 'color':
                if campo not in request.POST:
                    continue
                val = (request.POST.get(campo) or '').strip()
                if not COLOR_HEX_RE.match(val):
                    errores.append(f'{fila.etiqueta}: debe tener formato hexadecimal #RRGGBB (ej. #5E4B8E).')
                else:
                    actualizaciones.append((fila, val, None))
            elif tipo == 'numero':
                if campo not in request.POST:
                    continue
                val_raw = request.POST.get(campo) or ''
                ok_num, val_norm, msg_num = _validar_numero_parametro(fila.clave, val_raw)
                if not ok_num:
                    errores.append(f'{fila.etiqueta}: {msg_num}')
                else:
                    actualizaciones.append((fila, val_norm, None))
            elif tipo == 'booleano':
                if f'presente_{fila.clave}' not in request.POST and campo not in request.POST:
                    continue
                val = 'true' if request.POST.get(campo) in ('on', 'true', '1') else 'false'
                actualizaciones.append((fila, val, None))
            else:
                if campo not in request.POST:
                    continue
                # texto / texto_largo (autoescape protege contra HTML al renderizar)
                val = (request.POST.get(campo) or '').strip()
                if fila.clave in ('nombre_restaurante', 'landing_titulo', 'landing_boton') and not val:
                    errores.append(f'{fila.etiqueta}: este campo no puede quedar vacío.')
                else:
                    actualizaciones.append((fila, val, None))

        if errores:
            # Si se guardaron imágenes temporales en esta petición fallida, limpiarlas
            for _, nuevo_val, anterior in actualizaciones:
                if anterior is not None and nuevo_val:
                    _eliminar_imagen_anterior(nuevo_val)
            for err in errores:
                messages.error(request, err)
        else:
            try:
                ahora = timezone.now()
                with transaction.atomic():
                    for fila, nuevo_val, _ in actualizaciones:
                        fila.valor = nuevo_val
                        fila.actualizado_en = ahora
                        fila.actualizado_por_id = request.usuario['id']
                        fila.save(update_fields=['valor', 'actualizado_en', 'actualizado_por'])
                # Borrar imágenes antiguas reemplazadas solo tras confirmar la transacción
                for _, nuevo_val, anterior in actualizaciones:
                    if anterior and anterior != nuevo_val:
                        _eliminar_imagen_anterior(anterior)
                invalidar_cache_config()
                messages.success(request, 'Configuración guardada y aplicada correctamente.')
                return redirect(f"/administracion/configuracion/?tab={tab}")
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))

    campos_grupo = []
    if tab in _GRUPOS_VALIDOS:
        filas = (
            Configuracion.objects.filter(grupo=tab)
            .exclude(clave='zonas_mesas_catalogo')
            .order_by('orden', 'clave')
        )
        for f in filas:
            media_url = ''
            if f.tipo == 'imagen' and f.valor:
                limpio = f.valor.strip().lstrip('/')
                media_url = '/' + settings.MEDIA_URL.strip('/') + '/' + limpio
            campos_grupo.append({
                'clave': f.clave,
                'valor': f.valor,
                'tipo': f.tipo,
                'etiqueta': f.etiqueta,
                'media_url': media_url,
            })

    modulos_landing = list(LandingModulo.objects.all().order_by('orden', 'id'))
    modulo_form = LandingModuloForm(initial={'orden': (len(modulos_landing) + 1)})

    return render(
        request,
        'administracion/configuracion.html',
        {
            'tab': tab,
            'grupos': GRUPOS_CONFIG,
            'campos_grupo': campos_grupo,
            'modulos_landing': modulos_landing,
            'modulo_form': modulo_form,
            'iconos_catalogo': ICONOS_BI_CATALOGO,
        },
    )


# ----------------------------------------------------------------------------
# TARJETAS DE MÓDULOS DE LA LANDING (Pantalla 10)
# ----------------------------------------------------------------------------

@require_POST
@roles_permitidos('administrador')
def landing_modulo_crear(request: HttpRequest) -> HttpResponse:
    """Crea una nueva tarjeta de módulo para la landing pública."""
    form = LandingModuloForm(request.POST)
    if form.is_valid():
        datos = form.cleaned_data
        try:
            with transaction.atomic():
                LandingModulo.objects.create(
                    titulo=datos['titulo'],
                    descripcion=datos['descripcion'],
                    icono=datos['icono'],
                    orden=datos['orden'],
                    visible=bool(datos['visible']),
                    actualizado_en=timezone.now(),
                )
            invalidar_cache_config()
            messages.success(request, f"Tarjeta «{datos['titulo']}» creada correctamente.")
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)

    return redirect('/administracion/configuracion/?tab=modulos')


@roles_permitidos('administrador')
def landing_modulo_editar(request: HttpRequest, modulo_id: int) -> HttpResponse:
    """Edita una tarjeta de módulo existente de la landing."""
    modulo = get_object_or_404(LandingModulo, id=modulo_id)
    if request.method == 'POST':
        form = LandingModuloForm(request.POST)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                with transaction.atomic():
                    modulo.titulo = datos['titulo']
                    modulo.descripcion = datos['descripcion']
                    modulo.icono = datos['icono']
                    modulo.orden = datos['orden']
                    modulo.visible = bool(datos['visible'])
                    modulo.actualizado_en = timezone.now()
                    modulo.save()
                invalidar_cache_config()
                messages.success(request, f"Tarjeta «{modulo.titulo}» actualizada.")
                return redirect('/administracion/configuracion/?tab=modulos')
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))
    else:
        form = LandingModuloForm(initial={
            'titulo': modulo.titulo,
            'descripcion': modulo.descripcion,
            'icono': modulo.icono,
            'orden': modulo.orden,
            'visible': modulo.visible,
        })

    return render(
        request,
        'administracion/landing_modulo_editar.html',
        {
            'modulo': modulo,
            'form': form,
            'iconos_catalogo': ICONOS_BI_CATALOGO,
        },
    )


@require_POST
@roles_permitidos('administrador')
def landing_modulo_visibilidad(request: HttpRequest, modulo_id: int) -> HttpResponse:
    """Muestra u oculta una tarjeta en la landing pública."""
    modulo = get_object_or_404(LandingModulo, id=modulo_id)
    try:
        with transaction.atomic():
            modulo.visible = not modulo.visible
            modulo.actualizado_en = timezone.now()
            modulo.save(update_fields=['visible', 'actualizado_en'])
        invalidar_cache_config()
        estado_txt = 'visible' if modulo.visible else 'oculta'
        messages.success(request, f'Tarjeta «{modulo.titulo}» ahora está {estado_txt}.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))
    return redirect('/administracion/configuracion/?tab=modulos')


@require_POST
@roles_permitidos('administrador')
def landing_modulo_orden(request: HttpRequest, modulo_id: int) -> HttpResponse:
    """Reordena una tarjeta hacia arriba, abajo o al número indicado."""
    modulo = get_object_or_404(LandingModulo, id=modulo_id)
    direccion = (request.POST.get('direccion') or '').strip().lower()

    try:
        with transaction.atomic():
            todos = list(LandingModulo.objects.all().order_by('orden', 'id'))
            idx = next((i for i, m in enumerate(todos) if m.id == modulo.id), None)
            if idx is not None:
                if direccion == 'subir' and idx > 0:
                    vecino = todos[idx - 1]
                    todos[idx - 1], todos[idx] = todos[idx], todos[idx - 1]
                elif direccion == 'bajar' and idx < len(todos) - 1:
                    todos[idx + 1], todos[idx] = todos[idx], todos[idx + 1]
                ahora = timezone.now()
                for pos, item in enumerate(todos, start=1):
                    if item.orden != pos:
                        item.orden = pos
                        item.actualizado_en = ahora
                        item.save(update_fields=['orden', 'actualizado_en'])
        invalidar_cache_config()
        messages.success(request, 'Orden de tarjetas actualizado.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('/administracion/configuracion/?tab=modulos')


@require_POST
@roles_permitidos('administrador')
def landing_modulo_eliminar(request: HttpRequest, modulo_id: int) -> HttpResponse:
    """Elimina una tarjeta de la landing pública."""
    modulo = get_object_or_404(LandingModulo, id=modulo_id)
    titulo = modulo.titulo
    try:
        with transaction.atomic():
            modulo.delete()
        invalidar_cache_config()
        messages.success(request, f'Tarjeta «{titulo}» eliminada.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))
    return redirect('/administracion/configuracion/?tab=modulos')


# ----------------------------------------------------------------------------
# CATÁLOGOS ADMINISTRATIVOS (Pantalla 16): Ingredientes, Recetas y Días especiales
# ----------------------------------------------------------------------------

@roles_permitidos('administrador')
def catalogos(request: HttpRequest) -> HttpResponse:
    """Gestión de ingredientes, recetas (plato_ingrediente) y días especiales."""
    tab = (request.GET.get('tab') or 'ingredientes').strip().lower()
    if tab not in ('ingredientes', 'recetas', 'dias'):
        tab = 'ingredientes'

    ingredientes = list(Ingrediente.objects.all().order_by('nombre'))
    recetas = list(
        PlatoIngrediente.objects.select_related('plato', 'ingrediente')
        .all()
        .order_by('plato__nombre', 'ingrediente__nombre')
    )
    dias_especiales = list(DiaEspecial.objects.all().order_by('-fecha'))

    return render(
        request,
        'administracion/catalogos.html',
        {
            'tab': tab,
            'ingredientes': ingredientes,
            'recetas': recetas,
            'dias_especiales': dias_especiales,
            'ing_form': IngredienteForm(initial={'stock_actual': '0.00', 'stock_minimo': '5.00'}),
            'receta_form': RecetaItemForm(),
            'dia_form': DiaEspecialForm(),
        },
    )


@require_POST
@roles_permitidos('administrador')
def ingrediente_crear(request: HttpRequest) -> HttpResponse:
    from decimal import Decimal
    from nucleo.db import SP_REPONER_INGREDIENTE, llamar_procedimiento

    form = IngredienteForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                ing = Ingrediente.objects.create(
                    nombre=d['nombre'],
                    unidad=d['unidad'],
                    stock_actual=Decimal('0.00'),
                    stock_minimo=d['stock_minimo'],
                )
                if d['stock_actual'] > Decimal('0.00'):
                    llamar_procedimiento(
                        SP_REPONER_INGREDIENTE,
                        [ing.id, d['stock_actual'], request.usuario['id']],
                    )
            messages.success(request, f"Ingrediente «{d['nombre']}» registrado.")
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)
    return redirect('/administracion/catalogos/?tab=ingredientes')


@require_POST
@roles_permitidos('administrador')
def ingrediente_eliminar(request: HttpRequest, ingrediente_id: int) -> HttpResponse:
    ing = get_object_or_404(Ingrediente, id=ingrediente_id)
    nombre = ing.nombre
    try:
        with transaction.atomic():
            ing.delete()
        messages.success(request, f'Ingrediente «{nombre}» eliminado.')
    except IntegrityError:
        messages.warning(
            request,
            f'No se puede eliminar «{nombre}» porque forma parte de recetas, movimientos de inventario o alertas.',
        )
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))
    return redirect('/administracion/catalogos/?tab=ingredientes')


@require_POST
@roles_permitidos('administrador')
def receta_guardar(request: HttpRequest) -> HttpResponse:
    form = RecetaItemForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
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
                        [int(d['plato_id']), int(d['ingrediente_id']), d['cantidad_por_plato']],
                    )
            messages.success(request, 'Ingrediente guardado en la receta del plato.')
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)
    return redirect('/administracion/catalogos/?tab=recetas')


@require_POST
@roles_permitidos('administrador')
def receta_eliminar(request: HttpRequest, plato_id: int, ingrediente_id: int) -> HttpResponse:
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    'DELETE FROM plato_ingrediente WHERE plato_id = %s AND ingrediente_id = %s;',
                    [plato_id, ingrediente_id],
                )
        messages.success(request, 'Ingrediente retirado de la receta.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))
    return redirect('/administracion/catalogos/?tab=recetas')


@require_POST
@roles_permitidos('administrador')
def dia_especial_crear(request: HttpRequest) -> HttpResponse:
    form = DiaEspecialForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                DiaEspecial.objects.create(fecha=d['fecha'], nombre=d['nombre'])
            messages.success(request, f"Día especial «{d['nombre']}» registrado.")
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)
    return redirect('/administracion/catalogos/?tab=dias')


@require_POST
@roles_permitidos('administrador')
def dia_especial_eliminar(request: HttpRequest, dia_id: int) -> HttpResponse:
    dia = get_object_or_404(DiaEspecial, id=dia_id)
    nom = dia.nombre
    try:
        with transaction.atomic():
            dia.delete()
        messages.success(request, f'Día especial «{nom}» eliminado.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))
    return redirect('/administracion/catalogos/?tab=dias')
