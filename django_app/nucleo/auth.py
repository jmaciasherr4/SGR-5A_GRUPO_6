"""
Servicio de autenticación propia por sesión contra la tabla usuario (PostgreSQL).
Verifica contraseñas con bcrypt (compatible con hashes $2a$ de pgcrypto).
No utiliza django.contrib.auth.
"""

import logging
from typing import Any

import bcrypt
from django.conf import settings
from django.db import DatabaseError
from django.http import HttpRequest

from nucleo.models import Usuario

logger = logging.getLogger(__name__)

SESSION_KEY_USUARIO_ID = 'usuario_id'
SESSION_KEY_ROL = 'rol'

ETIQUETAS_ROL: dict[str, str] = {
    'administrador': 'Administrador',
    'mesero': 'Mesero',
    'cajero': 'Cajero',
    'cocinero': 'Cocinero',
}

# Definición centralizada de opciones del menú lateral según matriz de permisos
_ITEMS_MENU: dict[str, dict[str, str]] = {
    'panel': {'clave': 'panel', 'titulo': 'Panel', 'url': '/panel/', 'icono': 'bi-speedometer2'},
    'usuarios': {'clave': 'usuarios', 'titulo': 'Usuarios', 'url': '/usuarios/', 'icono': 'bi-person'},
    'clientes': {'clave': 'clientes', 'titulo': 'Clientes', 'url': '/clientes/', 'icono': 'bi-people'},
    'mesas': {'clave': 'mesas', 'titulo': 'Mesas', 'url': '/mesas/', 'icono': 'bi-grid'},
    'menu': {'clave': 'menu', 'titulo': 'Menú', 'url': '/menu/', 'icono': 'bi-journal-text'},
    'pedidos': {'clave': 'pedidos', 'titulo': 'Pedidos', 'url': '/pedidos/', 'icono': 'bi-receipt'},
    'cocina': {'clave': 'cocina', 'titulo': 'Cocina', 'url': '/cocina/', 'icono': 'bi-fire'},
    'facturacion': {'clave': 'facturacion', 'titulo': 'Facturación', 'url': '/facturacion/', 'icono': 'bi-cash-coin'},
    'reservas': {'clave': 'reservas', 'titulo': 'Reservas', 'url': '/reservas/', 'icono': 'bi-calendar-check'},
    'inventario': {'clave': 'inventario', 'titulo': 'Inventario', 'url': '/inventario/', 'icono': 'bi-box-seam'},
    'reportes': {'clave': 'reportes', 'titulo': 'Reportes', 'url': '/reportes/', 'icono': 'bi-graph-up'},
    'configuracion': {'clave': 'configuracion', 'titulo': 'Configuración', 'url': '/administracion/configuracion/', 'icono': 'bi-gear'},
    'salud': {'clave': 'salud', 'titulo': 'Salud BD', 'url': '/salud/', 'icono': 'bi-heart-pulse'},
}

PERMISOS_MENU_POR_ROL: dict[str, list[str]] = {
    'administrador': [
        'panel',
        'usuarios',
        'clientes',
        'mesas',
        'menu',
        'pedidos',
        'cocina',
        'facturacion',
        'reservas',
        'inventario',
        'reportes',
        'configuracion',
    ],
    'mesero': [
        'panel',
        'clientes',
        'mesas',
        'menu',
        'pedidos',
        'reservas',
    ],
    'cajero': [
        'panel',
        'facturacion',
    ],
    'cocinero': [
        'panel',
        'menu',
        'cocina',
    ],
}


def _calcular_iniciales(nombres: str, apellidos: str, username: str) -> str:
    n = (nombres or '').strip()
    a = (apellidos or '').strip()
    if n and a:
        return (n[0] + a[0]).upper()
    if n:
        return n[:2].upper()
    return (username or 'US')[:2].upper()


def _verificar_bcrypt(password_plano: str, password_hash: str) -> bool:
    """Verifica contraseña en texto plano contra hash bcrypt ($2a$ o $2b$)."""
    if not password_plano or not password_hash:
        return False
    try:
        return bcrypt.checkpw(
            password_plano.encode('utf-8'),
            password_hash.encode('utf-8'),
        )
    except (ValueError, TypeError):
        return False


def autenticar_usuario(
    request: HttpRequest,
    username: str,
    password: str,
) -> tuple[bool, str | None, dict[str, Any] | None]:
    """
    Valida credenciales contra la tabla usuario.
    Si es exitoso, regenera la clave de sesión (cycle_key) y guarda usuario_id y rol.
    Retorna (ok, mensaje_error, datos_usuario).
    """
    usuario_limpio = (username or '').strip()
    if not usuario_limpio or not password:
        return False, 'Debes ingresar tu usuario y contraseña.', None

    try:
        usuario = (
            Usuario.objects.select_related('rol', 'persona')
            .filter(username=usuario_limpio)
            .first()
        )
    except DatabaseError as exc:
        logger.error('Error al consultar usuario en login: %s', type(exc).__name__)
        return False, 'No fue posible validar tus credenciales en este momento.', None

    if usuario is None:
        return False, 'Usuario o contraseña incorrectos.', None

    if not usuario.activo:
        return False, 'Tu cuenta ha sido desactivada. Comunícate con el administrador.', None

    if not _verificar_bcrypt(password, usuario.password_hash):
        return False, 'Usuario o contraseña incorrectos.', None

    # Prevenir fijación de sesión regenerando el identificador de sesión
    request.session.cycle_key()
    request.session[SESSION_KEY_USUARIO_ID] = int(usuario.id)
    request.session[SESSION_KEY_ROL] = usuario.rol.nombre

    datos = {
        'id': int(usuario.id),
        'persona_id': int(usuario.persona_id),
        'username': usuario.username,
        'rol_id': int(usuario.rol_id),
        'rol': usuario.rol.nombre,
        'rol_etiqueta': ETIQUETAS_ROL.get(usuario.rol.nombre, usuario.rol.nombre.title()),
        'nombres': usuario.persona.nombres,
        'apellidos': usuario.persona.apellidos,
        'nombre_completo': f'{usuario.persona.nombres} {usuario.persona.apellidos}'.strip(),
        'iniciales': _calcular_iniciales(
            usuario.persona.nombres, usuario.persona.apellidos, usuario.username
        ),
        'documento': usuario.persona.documento,
    }
    return True, None, datos


def obtener_usuario_actual(request: HttpRequest) -> dict[str, Any] | None:
    """
    Obtiene el diccionario del usuario autenticado desde la sesión verificando
    que continúe activo en PostgreSQL.
    """
    usuario_id = request.session.get(SESSION_KEY_USUARIO_ID)
    if not usuario_id:
        return None

    try:
        usuario = (
            Usuario.objects.select_related('rol', 'persona')
            .filter(id=usuario_id, activo=True)
            .first()
        )
    except DatabaseError as exc:
        logger.error('Error al cargar sesión de usuario: %s', type(exc).__name__)
        return None

    if usuario is None:
        # Usuario eliminado o desactivado durante la sesión
        request.session.flush()
        return None

    # Sincronizar rol en sesión por si cambió en base de datos
    if request.session.get(SESSION_KEY_ROL) != usuario.rol.nombre:
        request.session[SESSION_KEY_ROL] = usuario.rol.nombre

    return {
        'id': int(usuario.id),
        'persona_id': int(usuario.persona_id),
        'username': usuario.username,
        'rol_id': int(usuario.rol_id),
        'rol': usuario.rol.nombre,
        'rol_etiqueta': ETIQUETAS_ROL.get(usuario.rol.nombre, usuario.rol.nombre.title()),
        'nombres': usuario.persona.nombres,
        'apellidos': usuario.persona.apellidos,
        'nombre_completo': f'{usuario.persona.nombres} {usuario.persona.apellidos}'.strip(),
        'iniciales': _calcular_iniciales(
            usuario.persona.nombres, usuario.persona.apellidos, usuario.username
        ),
        'documento': usuario.persona.documento,
    }


def cerrar_sesion(request: HttpRequest) -> None:
    """Limpia por completo la sesión activa y su cookie."""
    request.session.flush()


def obtener_menu_usuario(usuario: dict[str, Any] | None) -> list[dict[str, str]]:
    """
    Devuelve la lista de opciones del menú permitidas para el rol del usuario.
    La opción /salud/ solo aparece en modo desarrollo (DEBUG=True).
    """
    if not usuario:
        return []

    claves = list(PERMISOS_MENU_POR_ROL.get(usuario.get('rol', ''), ['panel']))
    if settings.DEBUG and 'salud' not in claves:
        claves.append('salud')

    return [_ITEMS_MENU[c] for c in claves if c in _ITEMS_MENU]
