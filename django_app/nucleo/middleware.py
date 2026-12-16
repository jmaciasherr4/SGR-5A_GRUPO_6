"""
Middleware propio para cargar request.usuario en cada petición y evitar caché
de navegador en pantallas autenticadas.
"""

from django.http import HttpRequest, HttpResponse

from nucleo.auth import obtener_menu_usuario, obtener_usuario_actual


class UsuarioSesionMiddleware:
    """
    Inyecta request.usuario y request.menu_navegacion a partir de la sesión
    propia del sistema (sin django.contrib.auth).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        request.usuario = obtener_usuario_actual(request)
        request.menu_navegacion = obtener_menu_usuario(request.usuario)

        response = self.get_response(request)

        # Evitar que el botón Atrás muestre páginas protegidas tras cerrar sesión
        if request.usuario is not None or request.path.startswith(('/panel', '/usuarios', '/clientes', '/mesas', '/menu', '/pedidos', '/cocina', '/facturacion', '/reservas', '/inventario', '/reportes', '/administracion')):
            response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'

        return response
