"""
Gestión de configuración dinámica del sistema y módulos de la landing pública.
Lee desde las tablas configuracion y landing_modulo con respaldo por defecto en código.
"""

import logging
import re
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError
from django.http import HttpRequest

from nucleo.models import Configuracion, LandingModulo

logger = logging.getLogger(__name__)

_CACHE_KEY_CONFIG = 'sgr_configuracion_diccionario'
_CACHE_KEY_LANDING = 'sgr_landing_modulos_visibles'
_COLOR_HEX_RE = re.compile(r'^#[0-9a-fA-F]{6}$')
_ICONOS_BI_PERMITIDOS = frozenset({
    'bi-people', 'bi-grid-3x3-gap', 'bi-grid', 'bi-journal-text',
    'bi-receipt', 'bi-fire', 'bi-cash-coin', 'bi-graph-up',
    'bi-calendar-check', 'bi-box-seam', 'bi-shop', 'bi-shield-check',
    'bi-cup-hot', 'bi-clock-history', 'bi-heart-pulse', 'bi-sliders',
})

ICONOS_BI_CATALOGO: list[tuple[str, str]] = [
    ('bi-people', 'Clientes / Personas'),
    ('bi-grid-3x3-gap', 'Mesas / Cuadrícula'),
    ('bi-grid', 'Módulos'),
    ('bi-journal-text', 'Menú / Carta'),
    ('bi-receipt', 'Pedidos / Comandas'),
    ('bi-fire', 'Cocina'),
    ('bi-cash-coin', 'Caja / Facturación'),
    ('bi-graph-up', 'Reportes / Gráficos'),
    ('bi-calendar-check', 'Reservas'),
    ('bi-box-seam', 'Inventario'),
    ('bi-shop', 'Restaurante / Local'),
    ('bi-shield-check', 'Seguridad / Roles'),
    ('bi-cup-hot', 'Bebidas / Café'),
    ('bi-clock-history', 'Historial / Tiempos'),
    ('bi-heart-pulse', 'Estado / Salud'),
    ('bi-sliders', 'Configuración'),
]

# Valores por defecto en código por si la tabla configuracion está vacía o no disponible
CONFIG_POR_DEFECTO: dict[str, str] = {
    'nombre_restaurante': 'Sistema de Gestión de Restaurante',
    'eslogan': 'Pedidos, cocina y caja en un solo lugar',
    'logo': '',
    'landing_titulo': 'Administra tu restaurante de forma simple',
    'landing_subtitulo': (
        'Coordina usuarios, clientes, mesas, menú, pedidos, cocina y caja '
        'desde una sola plataforma.'
    ),
    'landing_boton': 'Ingresar',
    'landing_imagen': '',
    'landing_pie': 'Proyecto integrador UTEQ',
    'contacto_telefono': '',
    'contacto_correo': '',
    'contacto_direccion': '',
    'contacto_horario': '',
    'color_primario': '#5E4B8E',
    'color_oscuro': '#4A3A73',
    'color_acento': '#827DB3',
    'color_fondo': '#F6F7FB',
    'iva_porcentaje': '15',
    'minutos_alerta_pedido': '20',
    'dias_proyeccion_stock': '14',
    'minutos_tolerancia_reserva': '15',
    'enviar_comprobante': 'true',
    'refresco_cocina_segundos': '15',
    'refresco_panel_segundos': '30',
}

MODULOS_LANDING_POR_DEFECTO: list[dict[str, Any]] = [
    {
        'id': 1,
        'orden': 1,
        'titulo': 'Clientes',
        'descripcion': 'Registro y consulta de clientes con su historial de reservas.',
        'icono': 'bi-people',
    },
    {
        'id': 2,
        'orden': 2,
        'titulo': 'Mesas y reservas',
        'descripcion': 'Estado de las mesas en tiempo real y reservas por fecha y hora.',
        'icono': 'bi-grid-3x3-gap',
    },
    {
        'id': 3,
        'orden': 3,
        'titulo': 'Menú',
        'descripcion': 'Platos y categorías, con control de disponibilidad y precios.',
        'icono': 'bi-journal-text',
    },
    {
        'id': 4,
        'orden': 4,
        'titulo': 'Pedidos',
        'descripcion': 'Toma de pedidos por mesa o para llevar, con total automático.',
        'icono': 'bi-receipt',
    },
    {
        'id': 5,
        'orden': 5,
        'titulo': 'Cocina',
        'descripcion': 'Tablero con los pedidos pendientes, en preparación y listos.',
        'icono': 'bi-fire',
    },
    {
        'id': 6,
        'orden': 6,
        'titulo': 'Caja y facturación',
        'descripcion': 'Cobro de pedidos entregados, formas de pago y cierre diario.',
        'icono': 'bi-cash-coin',
    },
]


def validar_color_hex(valor: str, defecto: str) -> str:
    """Valida un color hexadecimal #RRGGBB antes de inyectarlo en CSS."""
    limpio = (valor or '').strip()
    if _COLOR_HEX_RE.match(limpio):
        return limpio
    return defecto


def invalidar_cache_config() -> None:
    """Limpia la caché de configuración y módulos de landing al guardar cambios."""
    cache.delete(_CACHE_KEY_CONFIG)
    cache.delete(_CACHE_KEY_LANDING)


def _resolver_ruta_media(valor: str) -> str:
    """Convierte un nombre relativo guardado en BD en URL de MEDIA_URL segura."""
    limpio = (valor or '').strip().lstrip('/')
    if not limpio or '..' in limpio:
        return ''
    base = '/' + settings.MEDIA_URL.strip('/') + '/'
    return f'{base}{limpio}'


def obtener_config() -> dict[str, Any]:
    """
    Devuelve un diccionario clave -> valor con toda la configuración del sistema,
    completando con valores por defecto y validando los colores #RRGGBB.
    """
    en_cache = cache.get(_CACHE_KEY_CONFIG)
    if en_cache is not None:
        return en_cache

    resultado: dict[str, Any] = dict(CONFIG_POR_DEFECTO)
    try:
        filas = Configuracion.objects.all().values_list('clave', 'valor')
        for clave, valor in filas:
            if clave in resultado and valor is not None:
                resultado[clave] = str(valor)
            elif clave and valor is not None:
                resultado[clave] = str(valor)
    except DatabaseError as exc:
        logger.warning('No se pudo leer tabla configuracion, usando valores por defecto: %s', type(exc).__name__)

    # Validar colores estrictamente contra ^#[0-9a-fA-F]{6}$
    resultado['color_primario'] = validar_color_hex(
        resultado.get('color_primario', ''), CONFIG_POR_DEFECTO['color_primario']
    )
    resultado['color_oscuro'] = validar_color_hex(
        resultado.get('color_oscuro', ''), CONFIG_POR_DEFECTO['color_oscuro']
    )
    resultado['color_acento'] = validar_color_hex(
        resultado.get('color_acento', ''), CONFIG_POR_DEFECTO['color_acento']
    )
    resultado['color_fondo'] = validar_color_hex(
        resultado.get('color_fondo', ''), CONFIG_POR_DEFECTO['color_fondo']
    )

    # URLs resueltas para imágenes cargadas (logo / landing_imagen)
    resultado['logo_url'] = _resolver_ruta_media(resultado.get('logo', ''))
    resultado['landing_imagen_url'] = _resolver_ruta_media(resultado.get('landing_imagen', ''))

    cache.set(_CACHE_KEY_CONFIG, resultado, timeout=300)
    return resultado


def obtener_landing_modulos() -> list[dict[str, Any]]:
    """
    Devuelve la lista ordenada de tarjetas visibles de la landing pública.
    """
    en_cache = cache.get(_CACHE_KEY_LANDING)
    if en_cache is not None:
        return en_cache

    modulos: list[dict[str, Any]] = []
    try:
        registros = LandingModulo.objects.filter(visible=True).order_by('orden', 'id')
        for m in registros:
            icono = m.icono if m.icono in _ICONOS_BI_PERMITIDOS else 'bi-grid'
            modulos.append({
                'id': m.id,
                'orden': m.orden,
                'titulo': m.titulo,
                'descripcion': m.descripcion,
                'icono': icono,
            })
    except DatabaseError as exc:
        logger.warning('No se pudo leer tabla landing_modulo, usando tarjetas por defecto: %s', type(exc).__name__)

    if not modulos:
        modulos = list(MODULOS_LANDING_POR_DEFECTO)

    cache.set(_CACHE_KEY_LANDING, modulos, timeout=300)
    return modulos


def configuracion_sitio(request: HttpRequest) -> dict[str, Any]:
    """
    Context processor disponible en todas las plantillas de Django.
    """
    return {
        'config': obtener_config(),
        'landing_modulos': obtener_landing_modulos(),
        'mostrar_cuentas_prueba': getattr(settings, 'MOSTRAR_CUENTAS_PRUEBA', False),
    }
