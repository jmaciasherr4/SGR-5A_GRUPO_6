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
from nucleo.configuracion import obtener_config
from nucleo.db import (
    CUR_PEDIDOS_DEMORADOS,
    CUR_PEDIDOS_SIN_FACTURA,
    FN_VENTAS_POR_FECHA,
    VW_ESTADO_MESAS,
    VW_PEDIDOS_COCINA,
    VW_STOCK_CRITICO,
    consultar_vista,
    llamar_funcion,
)
from nucleo.decoradores import login_requerido
from nucleo.models import (
    Configuracion,
    Factura,
    Ingrediente,
    LandingModulo,
    Mesa,
    Pedido,
    Plato,
    Reserva,
)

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


def _entero_config(config: dict, clave: str, defecto: int, minimo: int = 1) -> int:
    try:
        val = int(config.get(clave, defecto))
        return val if val >= minimo else defecto
    except (TypeError, ValueError):
        return defecto


def _construir_datos_panel(rol: str) -> dict:
    """
    Construye indicadores y widgets operativos filtrados por rol usando
    objetos reales de PostgreSQL (sin duplicar lógica ni exponer datos ajenos al rol).
    """
    config = obtener_config()
    minutos_alerta = _entero_config(config, 'minutos_alerta_pedido', 20, 1)
    tolerancia_res = _entero_config(config, 'minutos_tolerancia_reserva', 15, 0)
    refresco_panel = _entero_config(config, 'refresco_panel_segundos', 30, 5)

    ahora_local = timezone.localtime(timezone.now())
    hoy = ahora_local.date()

    indicadores = {
        'pedidos_activos': 0,
        'ventas_hoy': Decimal('0.00'),
        'mesas_libres': 0,
        'mesas_ocupadas': 0,
        'mesas_total': 0,
        'ingredientes_riesgo': 0,
    }
    urgentes = []
    listos_entregar = []
    pendientes_factura = []
    reservas_pendientes = []
    stock_riesgo = []
    error_bd = False

    try:
        if rol in ('administrador', 'mesero', 'cocinero'):
            pedidos_cocina = consultar_vista(VW_PEDIDOS_COCINA)
            indicadores['pedidos_activos'] = len(pedidos_cocina)
            demorados = llamar_funcion(CUR_PEDIDOS_DEMORADOS, [minutos_alerta], retorna_tabla=True)
            for d in demorados:
                min_esp = float(d.get('minutos_espera') or 0)
                es_critico = (d.get('nivel') == 'CRÍTICO') or (min_esp > minutos_alerta)
                if es_critico or len(urgentes) < 8:
                    urgentes.append({
                        'pedido_id': d['pedido_id'],
                        'tipo': d.get('tipo', 'mesa'),
                        'mesa': d.get('mesa'),
                        'estado': d.get('estado', ''),
                        'minutos_espera': round(min_esp),
                        'critico': es_critico,
                    })

        if rol in ('administrador', 'cajero'):
            ventas_hoy = llamar_funcion(FN_VENTAS_POR_FECHA, [hoy])
            indicadores['ventas_hoy'] = ventas_hoy if ventas_hoy is not None else Decimal('0.00')
            sin_facturar = llamar_funcion(CUR_PEDIDOS_SIN_FACTURA, retorna_tabla=True)
            for sf in sin_facturar[:10]:
                pendientes_factura.append({
                    'pedido_id': sf['pedido_id'],
                    'tipo': sf.get('tipo', 'mesa'),
                    'mesa': sf.get('mesa'),
                    'total': float(sf.get('total') or 0),
                    'horas_sin_facturar': float(sf.get('horas_sin_facturar') or 0),
                })

        if rol in ('administrador', 'mesero'):
            mesas = consultar_vista(VW_ESTADO_MESAS)
            indicadores['mesas_total'] = len(mesas)
            indicadores['mesas_libres'] = sum(1 for m in mesas if m.get('estado') == 'libre')
            indicadores['mesas_ocupadas'] = sum(1 for m in mesas if m.get('estado') == 'ocupada')

            qs_listos = (
                Pedido.objects.select_related('mesa')
                .filter(estado='listo')
                .order_by('creado_en')[:10]
            )
            for p in qs_listos:
                listos_entregar.append({
                    'pedido_id': p.id,
                    'tipo': p.tipo,
                    'mesa': p.mesa.numero if p.mesa else None,
                    'total': float(p.total),
                    'minutos': max(0, round((timezone.now() - p.creado_en).total_seconds() / 60)),
                })

            qs_res = (
                Reserva.objects.select_related('cliente__persona', 'mesa')
                .filter(estado='activa', fecha__gte=hoy)
                .order_by('fecha', 'hora_inicio')[:12]
            )
            minutos_ahora = ahora_local.hour * 60 + ahora_local.minute
            for r in qs_res:
                min_res = r.hora_inicio.hour * 60 + r.hora_inicio.minute
                atraso = (minutos_ahora - min_res) if r.fecha == hoy else -999
                reservas_pendientes.append({
                    'id': r.id,
                    'cliente': f'{r.cliente.persona.nombres} {r.cliente.persona.apellidos}'.strip(),
                    'mesa_numero': r.mesa.numero,
                    'mesa_zona': r.mesa.zona,
                    'fecha': r.fecha.strftime('%d/%m/%Y'),
                    'es_hoy': r.fecha == hoy,
                    'hora': r.hora_inicio.strftime('%H:%M'),
                    'num_personas': r.num_personas,
                    'con_retraso': r.fecha == hoy and atraso >= tolerancia_res,
                    'proxima': r.fecha == hoy and -60 <= atraso < tolerancia_res,
                })

        if rol == 'administrador':
            stock_critico = consultar_vista(VW_STOCK_CRITICO)
            indicadores['ingredientes_riesgo'] = len(stock_critico)
            for s in stock_critico[:10]:
                stock_riesgo.append({
                    'ingrediente': s.get('ingrediente', ''),
                    'unidad': s.get('unidad', ''),
                    'stock_actual': float(s.get('stock_actual') or 0),
                    'stock_minimo': float(s.get('stock_minimo') or 0),
                    'nivel': s.get('nivel', 'bajo'),
                })
    except DatabaseError as exc:
        logger.error('Error al cargar indicadores operativos del panel: %s', type(exc).__name__)
        error_bd = True

    return {
        'indicadores': indicadores,
        'urgentes': urgentes,
        'listos_entregar': listos_entregar,
        'pendientes_factura': pendientes_factura,
        'reservas_pendientes': reservas_pendientes,
        'stock_riesgo': stock_riesgo,
        'minutos_alerta': minutos_alerta,
        'tolerancia_res': tolerancia_res,
        'refresco_panel_segundos': refresco_panel,
        'timestamp': ahora_local.strftime('%H:%M:%S'),
        'error_bd': error_bd,
    }


@login_requerido
def panel(request: HttpRequest) -> HttpResponse:
    """
    Panel operativo adaptado al rol activo, alimentado desde los elementos
    programables de PostgreSQL con actualización periódica controlada.
    """
    rol = request.usuario.get('rol', '')
    datos = _construir_datos_panel(rol)
    if datos['error_bd']:
        messages.warning(request, 'No fue posible actualizar algunos indicadores de la base de datos.')

    return render(
        request,
        'nucleo/panel.html',
        {
            **datos,
            'rol_actual': rol,
            'es_admin': rol == 'administrador',
            'es_mesero': rol in ('administrador', 'mesero'),
            'es_cajero': rol in ('administrador', 'cajero'),
            'es_cocinero': rol in ('administrador', 'cocinero'),
        },
    )


@login_requerido
def panel_alertas_json(request: HttpRequest) -> JsonResponse:
    """Endpoint JSON de widgets operativos para refresco parcial del panel."""
    rol = request.usuario.get('rol', '')
    datos = _construir_datos_panel(rol)
    datos_json = {
        'ok': not datos['error_bd'],
        'rol': rol,
        'timestamp': datos['timestamp'],
        'indicadores': {
            **datos['indicadores'],
            'ventas_hoy': float(datos['indicadores']['ventas_hoy']),
        },
        'urgentes': datos['urgentes'],
        'listos_entregar': datos['listos_entregar'],
        'pendientes_factura': datos['pendientes_factura'],
        'reservas_pendientes': datos['reservas_pendientes'],
        'stock_riesgo': datos['stock_riesgo'],
    }
    return JsonResponse(datos_json)


@login_requerido
def api_autocompletar(request: HttpRequest, tipo: str) -> JsonResponse:
    """
    Endpoint unificado de autocompletado (máximo 10 resultados, parametrizado y con
    control de permisos por rol). Tipos: clientes, ingredientes, platos, mesas, zonas, unidades.
    """
    from django.db.models import Count, Q

    rol = request.usuario.get('rol', '')
    tipo_norm = (tipo or '').strip().lower()
    q = (request.GET.get('q') or '').strip()

    permisos_tipo = {
        'clientes': ('administrador', 'mesero', 'cajero'),
        'ingredientes': ('administrador',),
        'platos': ('administrador', 'mesero', 'cocinero'),
        'mesas': ('administrador', 'mesero'),
        'zonas': ('administrador', 'mesero'),
        'unidades': ('administrador',),
    }
    if tipo_norm not in permisos_tipo:
        return JsonResponse({'ok': False, 'error': 'Tipo de autocompletado no válido.'}, status=404)
    if rol not in permisos_tipo[tipo_norm]:
        return JsonResponse({'ok': False, 'error': 'Sin permiso para consultar este catálogo.'}, status=403)

    resultados: list[dict] = []
    if tipo_norm == 'clientes':
        from nucleo.models import Cliente

        qs = Cliente.objects.select_related('persona').order_by('persona__apellidos', 'persona__nombres')
        if q:
            qs = qs.filter(
                Q(persona__nombres__icontains=q)
                | Q(persona__apellidos__icontains=q)
                | Q(persona__documento__icontains=q)
                | Q(persona__correo__icontains=q)
            )
        for c in qs[:10]:
            nombre_comp = f'{c.persona.nombres} {c.persona.apellidos}'.strip()
            correo = c.persona.correo or ''
            resultados.append({
                'id': c.id,
                'nombre': nombre_comp,
                'label': f'{nombre_comp} ({c.persona.documento})',
                'sublabel': f'Cédula {c.persona.documento}' + (f' · {correo}' if correo else ''),
                'documento': c.persona.documento,
                'telefono': c.persona.telefono or '',
                'correo': correo,
            })

    elif tipo_norm == 'ingredientes':
        qs = Ingrediente.objects.order_by('nombre')
        if q:
            qs = qs.filter(Q(nombre__icontains=q) | Q(unidad__icontains=q))
        for ing in qs[:10]:
            resultados.append({
                'id': ing.id,
                'nombre': ing.nombre,
                'label': ing.nombre,
                'sublabel': f'Stock: {ing.stock_actual} {ing.unidad} (mín. {ing.stock_minimo})',
                'unidad': ing.unidad,
                'stock_actual': str(ing.stock_actual),
                'stock_minimo': str(ing.stock_minimo),
            })

    elif tipo_norm == 'platos':
        qs = Plato.objects.select_related('categoria').order_by('nombre')
        solo_activos = request.GET.get('activos') == '1'
        if solo_activos:
            qs = qs.filter(activo=True)
        if q:
            qs = qs.filter(Q(nombre__icontains=q) | Q(categoria__nombre__icontains=q))
        for p in qs[:10]:
            resultados.append({
                'id': p.id,
                'nombre': p.nombre,
                'label': p.nombre,
                'sublabel': f'{p.categoria.nombre} · ${p.precio:.2f}' + ('' if p.activo else ' [Inactivo]'),
                'precio': f'{p.precio:.2f}',
                'categoria': p.categoria.nombre,
                'activo': p.activo,
            })

    elif tipo_norm == 'mesas':
        qs = Mesa.objects.order_by('numero')
        if q:
            if q.isdigit():
                qs = qs.filter(Q(numero=int(q)) | Q(zona__icontains=q))
            else:
                qs = qs.filter(zona__icontains=q)
        for m in qs[:10]:
            resultados.append({
                'id': m.id,
                'nombre': f'Mesa {m.numero:02d}',
                'label': f'Mesa #{m.numero} · {m.zona}',
                'sublabel': f'Capacidad {m.capacidad} personas · {m.estado}',
                'numero': m.numero,
                'zona': m.zona,
                'capacidad': m.capacidad,
                'estado': m.estado,
            })

    elif tipo_norm == 'zonas':
        from mesas.zonas_service import listar_zonas_con_mesas

        zonas_resumen, _ = listar_zonas_con_mesas(q)
        for z in zonas_resumen[:10]:
            resultados.append({
                'id': z['zona'],
                'nombre': z['zona'],
                'label': z['zona'],
                'sublabel': f"{z['total_mesas']} mesa(s)",
            })

    elif tipo_norm == 'unidades':
        existentes = list(
            Ingrediente.objects.values_list('unidad', flat=True).distinct().order_by('unidad')
        )
        sugerencias_base = ['kg', 'g', 'lb', 'l', 'ml', 'unidad', 'unid', 'paquete', 'botella']
        vistas = []
        vistos_lower = set()
        for u in existentes + sugerencias_base:
            limpia = (u or '').strip()
            if not limpia or limpia.lower() in vistos_lower:
                continue
            if q and q.lower() not in limpia.lower():
                continue
            vistos_lower.add(limpia.lower())
            vistas.append(limpia)
        for u in vistas[:10]:
            resultados.append({
                'id': u,
                'nombre': u,
                'label': u,
                'sublabel': 'Unidad existente' if u in existentes else 'Sugerencia estándar',
            })

    return JsonResponse({'ok': True, 'tipo': tipo_norm, 'resultados': resultados[:10]})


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
