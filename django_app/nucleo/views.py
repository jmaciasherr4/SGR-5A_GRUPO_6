"""
Vistas del módulo núcleo:
- Fase 0: verificación /salud/ (solo desarrollo)
- Fase 1: landing pública, login, logout (POST), panel por rol y errores 403/404
"""

import logging
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.db import DatabaseError, connection
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.csrf import csrf_failure as django_csrf_failure
from django.views.decorators.http import require_POST

from nucleo.auth import autenticar_usuario, cerrar_sesion
from nucleo.db import (
    FN_VENTAS_POR_FECHA,
    VW_ESTADO_MESAS,
    VW_PEDIDOS_COCINA,
    VW_STOCK_CRITICO,
    consultar_vista,
    llamar_funcion,
)
from nucleo.decoradores import login_requerido
from nucleo.models import Configuracion, Factura, LandingModulo, Pedido, Plato

logger = logging.getLogger(__name__)


def landing(request: HttpRequest) -> HttpResponse:
    """Landing page pública alimentada desde configuracion y landing_modulo."""
    return render(request, 'nucleo/landing.html')


def login_view(request: HttpRequest) -> HttpResponse:
    """Inicio de sesión propio mediante sesión y verificación bcrypt."""
    if getattr(request, 'usuario', None) is not None:
        return redirect('panel')

    next_url = (request.POST.get('next') or request.GET.get('next') or '').strip()
    username_previo = ''

    if request.method == 'POST':
        username_previo = (request.POST.get('username') or '').strip()
        password = request.POST.get('password') or ''

        ok, error, datos = autenticar_usuario(request, username_previo, password)
        if ok and datos is not None:
            messages.success(
                request,
                f"Bienvenido(a), {datos['nombre_completo']} ({datos['rol_etiqueta']}).",
            )
            if next_url and url_has_allowed_host_and_scheme(
                url=next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)
            return redirect('panel')

        messages.error(request, error or 'No se pudo iniciar sesión.')

    return render(
        request,
        'nucleo/login.html',
        {
            'next_url': next_url,
            'username_previo': username_previo,
        },
    )


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    """Cierra la sesión únicamente mediante método POST con token CSRF."""
    cerrar_sesion(request)
    messages.info(request, 'Has cerrado sesión correctamente.')
    return redirect('login')


@login_requerido
def panel(request: HttpRequest) -> HttpResponse:
    """
    Panel principal adaptado al rol activo, mostrando los 4 indicadores desde
    los elementos programables de PostgreSQL y los módulos permitidos.
    """
    indicadores = {
        'pedidos_activos': 0,
        'ventas_hoy': Decimal('0.00'),
        'mesas_libres': 0,
        'mesas_ocupadas': 0,
        'mesas_total': 0,
        'ingredientes_riesgo': 0,
    }

    try:
        hoy = timezone.localdate()
        pedidos_cocina = consultar_vista(VW_PEDIDOS_COCINA)
        ventas_hoy = llamar_funcion(FN_VENTAS_POR_FECHA, [hoy])
        mesas = consultar_vista(VW_ESTADO_MESAS)
        stock_critico = consultar_vista(VW_STOCK_CRITICO)

        indicadores['pedidos_activos'] = len(pedidos_cocina)
        indicadores['ventas_hoy'] = ventas_hoy if ventas_hoy is not None else Decimal('0.00')
        indicadores['mesas_total'] = len(mesas)
        indicadores['mesas_libres'] = sum(1 for m in mesas if m.get('estado') == 'libre')
        indicadores['mesas_ocupadas'] = sum(1 for m in mesas if m.get('estado') == 'ocupada')
        indicadores['ingredientes_riesgo'] = len(stock_critico)
    except DatabaseError as exc:
        logger.error('Error al cargar indicadores del panel: %s', type(exc).__name__)
        messages.warning(request, 'No fue posible actualizar algunos indicadores de la base de datos.')

    return render(request, 'nucleo/panel.html', {'indicadores': indicadores})


def modulo_en_construccion(
    request: HttpRequest,
    modulo_nombre: str,
    fase_prevista: str,
    descripcion: str,
) -> HttpResponse:
    """Vista temporal protegida por rol para enlaces de fases posteriores."""
    return render(
        request,
        'nucleo/en_construccion.html',
        {
            'modulo_nombre': modulo_nombre,
            'fase_prevista': fase_prevista,
            'descripcion': descripcion,
        },
    )


def error_404(request: HttpRequest, exception=None) -> HttpResponse:
    """Página amable 404 sin romper la sesión activa."""
    return render(request, 'nucleo/404.html', status=404)


def salud(request: HttpRequest) -> HttpResponse:
    """
    Muestra el estado de conexión con PostgreSQL, los conteos de tablas base,
    la existencia de configuración/landing y el inventario de elementos programables.
    Solo está disponible en entorno de desarrollo (DEBUG=True).
    """
    if not settings.DEBUG:
        raise Http404('La página de verificación solo está disponible en desarrollo.')

    db_conf = settings.DATABASES['default']
    contexto = {
        'db_ok': False,
        'db_host': db_conf.get('HOST', ''),
        'db_port': db_conf.get('PORT', ''),
        'db_name': db_conf.get('NAME', ''),
        'pg_version': None,
        'conteo_platos': 0,
        'conteo_pedidos': 0,
        'conteo_facturas': 0,
        'existe_configuracion': False,
        'existe_landing_modulo': False,
        'conteo_configuracion': 0,
        'conteo_landing_modulo': 0,
        'programables': {
            'fn': 0,
            'cur': 0,
            'sp': 0,
            'vw': 0,
            'trg_total': 0,
            'trg_habilitados': 0,
        },
        'disparadores': [],
        'faltantes': [],
        'error_mensaje': None,
    }

    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT version();')
            fila_ver = cursor.fetchone()
            contexto['pg_version'] = fila_ver[0] if fila_ver else 'Desconocida'

            cursor.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_type = 'BASE TABLE'
                  AND table_name IN ('configuracion', 'landing_modulo');
                """
            )
            tablas_encontradas = {fila[0] for fila in cursor.fetchall()}
            contexto['existe_configuracion'] = 'configuracion' in tablas_encontradas
            contexto['existe_landing_modulo'] = 'landing_modulo' in tablas_encontradas

            cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE p.prokind = 'f' AND p.proname LIKE 'fn\\_%' ESCAPE '\\') AS fn_count,
                    COUNT(*) FILTER (WHERE p.prokind = 'f' AND p.proname LIKE 'cur\\_%' ESCAPE '\\') AS cur_count,
                    COUNT(*) FILTER (WHERE p.prokind = 'p' AND p.proname LIKE 'sp\\_%' ESCAPE '\\') AS sp_count
                FROM pg_proc p
                JOIN pg_namespace n ON p.pronamespace = n.oid
                WHERE n.nspname = 'public';
                """
            )
            fn_count, cur_count, sp_count = cursor.fetchone()

            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.views
                WHERE table_schema = 'public'
                  AND table_name LIKE 'vw\\_%' ESCAPE '\\';
                """
            )
            vw_count = cursor.fetchone()[0]

            cursor.execute(
                """
                SELECT
                    t.tgname,
                    t.tgrelid::regclass::text AS tabla,
                    t.tgenabled
                FROM pg_trigger t
                JOIN pg_class c ON t.tgrelid = c.oid
                JOIN pg_namespace n ON c.relnamespace = n.oid
                WHERE n.nspname = 'public'
                  AND NOT t.tgisinternal
                  AND t.tgname LIKE 'trg\\_%' ESCAPE '\\'
                ORDER BY t.tgname;
                """
            )
            filas_trg = cursor.fetchall()
            disparadores = [
                {
                    'nombre': fila[0],
                    'tabla': fila[1],
                    'estado': fila[2],
                    'habilitado': fila[2] != 'D',
                }
                for fila in filas_trg
            ]

        contexto['conteo_platos'] = Plato.objects.count()
        contexto['conteo_pedidos'] = Pedido.objects.count()
        contexto['conteo_facturas'] = Factura.objects.count()
        if contexto['existe_configuracion']:
            contexto['conteo_configuracion'] = Configuracion.objects.count()
        if contexto['existe_landing_modulo']:
            contexto['conteo_landing_modulo'] = LandingModulo.objects.count()

        trg_total = len(disparadores)
        trg_habilitados = sum(1 for d in disparadores if d['habilitado'])

        contexto['programables'] = {
            'fn': int(fn_count),
            'cur': int(cur_count),
            'sp': int(sp_count),
            'vw': int(vw_count),
            'trg_total': trg_total,
            'trg_habilitados': trg_habilitados,
        }
        contexto['disparadores'] = disparadores

        faltantes = []
        if not contexto['existe_configuracion']:
            faltantes.append('Tabla configuracion (ejecutar database/cambios/01_configuracion_sistema.sql)')
        if not contexto['existe_landing_modulo']:
            faltantes.append('Tabla landing_modulo (ejecutar database/cambios/01_configuracion_sistema.sql)')
        if fn_count != 10:
            faltantes.append(f'Funciones fn_*: esperadas 10, encontradas {fn_count}')
        if cur_count != 10:
            faltantes.append(f'Cursores cur_*: esperados 10, encontrados {cur_count}')
        if sp_count != 10:
            faltantes.append(f'Procedimientos sp_*: esperados 10, encontrados {sp_count}')
        if vw_count != 10:
            faltantes.append(f'Vistas vw_*: esperadas 10, encontradas {vw_count}')
        if trg_total != 10 or trg_habilitados != 10:
            faltantes.append(
                f'Disparadores trg_*: esperados 10 habilitados, encontrados {trg_habilitados}/{trg_total}'
            )

        contexto['faltantes'] = faltantes
        contexto['db_ok'] = True

    except DatabaseError as exc:
        logger.error('Error al verificar salud de PostgreSQL: %s', type(exc).__name__)
        contexto['error_mensaje'] = 'No se pudo conectar o consultar la base de datos PostgreSQL.'

    return render(request, 'nucleo/salud.html', contexto)


def csrf_error_view(request: HttpRequest, reason: str = '') -> HttpResponse:
    """
    Maneja fallos CSRF devolviendo JSON en peticiones AJAX para que fetch no
    intente parsear HTML ni los confunda con errores de red.
    """
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse(
            {
                'ok': False,
                'codigo': 'csrf_invalido',
                'error': 'Token de seguridad CSRF inválido o expirado. Recarga la página e intenta nuevamente.',
            },
            status=403,
        )
    return django_csrf_failure(request, reason=reason)
