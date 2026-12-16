"""
Decoradores de autenticación y autorización por rol (@login_requerido y @roles_permitidos).
"""

from functools import wraps
from urllib.parse import quote

from django.contrib import messages
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render

from nucleo.auth import ETIQUETAS_ROL


def _es_peticion_ajax(request: HttpRequest) -> bool:
    return request.headers.get('X-Requested-With') == 'XMLHttpRequest'


def login_requerido(vista_func):
    """Exige que el usuario tenga una sesión activa; si no, redirige a /login/."""

    @wraps(vista_func)
    def _envuelta(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if getattr(request, 'usuario', None) is None:
            if _es_peticion_ajax(request):
                return JsonResponse(
                    {
                        'ok': False,
                        'codigo': 'sesion_expirada',
                        'error': 'Tu sesión ha expirado. Inicia sesión nuevamente.',
                    },
                    status=401,
                )
            messages.warning(request, 'Debes iniciar sesión para acceder a esta sección.')
            destino = quote(request.get_full_path(), safe='/')
            if destino and destino != '/login/':
                return redirect(f'/login/?next={destino}')
            return redirect('login')
        return vista_func(request, *args, **kwargs)

    return _envuelta


def roles_permitidos(*roles_validos: str):
    """
    Exige autenticación y que el rol del usuario esté dentro de roles_validos.
    Si no tiene permiso, responde HTTP 403 con una pantalla amable recuperable
    (manteniendo la sesión abierta para volver al panel o cerrar sesión).
    En peticiones AJAX devuelve JSON estructurado (401/403) en lugar de HTML.
    """

    def _decorador(vista_func):
        @wraps(vista_func)
        def _envuelta(request: HttpRequest, *args, **kwargs) -> HttpResponse:
            usuario = getattr(request, 'usuario', None)
            if usuario is None:
                if _es_peticion_ajax(request):
                    return JsonResponse(
                        {
                            'ok': False,
                            'codigo': 'sesion_expirada',
                            'error': 'Tu sesión ha expirado. Inicia sesión nuevamente.',
                        },
                        status=401,
                    )
                messages.warning(request, 'Debes iniciar sesión para acceder a esta sección.')
                destino = quote(request.get_full_path(), safe='/')
                if destino and destino != '/login/':
                    return redirect(f'/login/?next={destino}')
                return redirect('login')

            if usuario.get('rol') not in roles_validos:
                if _es_peticion_ajax(request):
                    return JsonResponse(
                        {
                            'ok': False,
                            'codigo': 'permiso_denegado',
                            'error': 'No tienes permisos para realizar esta acción.',
                        },
                        status=403,
                    )
                etiquetas_requeridas = [
                    ETIQUETAS_ROL.get(r, r.title()) for r in roles_validos
                ]
                return render(
                    request,
                    'nucleo/403.html',
                    {
                        'roles_requeridos': ', '.join(etiquetas_requeridas),
                        'ruta_inicio': '/panel/',
                    },
                    status=403,
                )

            return vista_func(request, *args, **kwargs)

        return _envuelta

    return _decorador
