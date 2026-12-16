"""
Pruebas de verificación de Fase 1:
- Configuración dinámica y context processor
- Landing pública desde configuracion y landing_modulo
- Login con bcrypt, rotación de sesión y MOSTRAR_CUENTAS_PRUEBA
- Panel por rol con 4 indicadores de PostgreSQL y menú filtrado
- Control de acceso 403, página 404, cabeceras no-caché, logout solo POST y CSRF
"""

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'restaurante_web.settings')

import django

django.setup()

from django.test import Client, override_settings

from nucleo.configuracion import CONFIG_POR_DEFECTO, validar_color_hex


def ejecutar_pruebas() -> None:
    print('=== PRUEBAS FASE 1 (Diseño, Configuración, Sesión y Roles) ===')

    # 1. Validación estricta de colores hexadecimales
    assert validar_color_hex('#12ABef', '#000000') == '#12ABef'
    assert validar_color_hex('red; } body{display:none', '#5E4B8E') == '#5E4B8E'
    assert validar_color_hex('#12345', '#5E4B8E') == '#5E4B8E'
    print('[OK] Validación regex ^#[0-9a-fA-F]{6}$ bloquea inyecciones CSS')

    client = Client()

    # 2. Landing pública generada desde configuracion y landing_modulo
    resp_landing = client.get('/', HTTP_HOST='127.0.0.1')
    assert resp_landing.status_code == 200
    html_landing = resp_landing.content.decode('utf-8')
    assert 'Administra tu restaurante de forma simple' in html_landing
    assert 'Mesas y reservas' in html_landing
    assert ':root' in html_landing and '--sgr-primario:' in html_landing
    print('[OK] Landing pública (/) renderiza configuración y tarjetas de landing_modulo')

    # 3. MOSTRAR_CUENTAS_PRUEBA controlado por entorno
    resp_login_oculto = client.get('/login/', HTTP_HOST='127.0.0.1')
    assert resp_login_oculto.status_code == 200
    assert 'Selector de rol de prueba' not in resp_login_oculto.content.decode('utf-8')

    with override_settings(MOSTRAR_CUENTAS_PRUEBA=True):
        resp_login_demo = client.get('/login/', HTTP_HOST='127.0.0.1')
        assert 'Selector de rol de prueba' in resp_login_demo.content.decode('utf-8')
    print('[OK] MOSTRAR_CUENTAS_PRUEBA oculta o muestra cuentas de prueba según .env')

    # 4. Login inválido rechazado
    resp_bad = client.post(
        '/login/',
        {'username': 'admin', 'password': 'clave_incorrecta'},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_bad.status_code == 200
    assert 'Usuario o contraseña incorrectos.' in resp_bad.content.decode('utf-8')
    print('[OK] Login con contraseña incorrecta rechazado sin acceso')

    # 5. Ruta protegida sin sesión redirige a login
    resp_anon = client.get('/panel/', HTTP_HOST='127.0.0.1')
    assert resp_anon.status_code == 302 and '/login/' in resp_anon.url
    print('[OK] Acceso anónimo a /panel/ redirige a /login/')

    # 6. Login como mesero1: rotación de clave de sesión + menú filtrado + 403 en /usuarios/
    clave_antes = client.session.session_key
    resp_mesero = client.post(
        '/login/',
        {'username': 'mesero1', 'password': 'admin123'},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_mesero.status_code == 302 and resp_mesero.url == '/panel/'
    assert client.session.session_key != clave_antes
    assert client.session.get('rol') == 'mesero'

    resp_panel_mesero = client.get('/panel/', HTTP_HOST='127.0.0.1')
    assert resp_panel_mesero.status_code == 200
    assert 'no-store' in resp_panel_mesero.headers.get('Cache-Control', '')
    html_mesero = resp_panel_mesero.content.decode('utf-8')
    assert 'Pedidos activos' in html_mesero
    assert 'href="/pedidos/"' in html_mesero
    assert 'href="/administracion/configuracion/"' not in html_mesero

    resp_403 = client.get('/administracion/configuracion/', HTTP_HOST='127.0.0.1')
    assert resp_403.status_code == 403
    html_403 = resp_403.content.decode('utf-8')
    assert 'Acceso denegado' in html_403
    assert 'href="/panel/"' in html_403

    # La sesión no se rompe tras un 403
    assert client.get('/panel/', HTTP_HOST='127.0.0.1').status_code == 200
    print('[OK] Mesero: cycle_key(), menú filtrado, cabeceras no-store y HTTP 403 recuperable')

    # 7. Página 404 sin romper sesión
    resp_404 = client.get('/ruta-que-no-existe/', HTTP_HOST='127.0.0.1')
    assert resp_404.status_code == 404
    assert 'Página no encontrada' in resp_404.content.decode('utf-8')
    assert client.get('/panel/', HTTP_HOST='127.0.0.1').status_code == 200
    print('[OK] Ruta inexistente devuelve HTTP 404 amable sin destruir la sesión')

    # 8. Logout solo POST y limpieza de sesión
    resp_get_logout = client.get('/logout/', HTTP_HOST='127.0.0.1')
    assert resp_get_logout.status_code == 405
    resp_post_logout = client.post('/logout/', HTTP_HOST='127.0.0.1')
    assert resp_post_logout.status_code == 302 and resp_post_logout.url == '/login/'
    assert client.get('/panel/', HTTP_HOST='127.0.0.1').status_code == 302
    print('[OK] Logout rechazado en GET (405), funcional en POST y bloquea reingreso')

    # 9. Verificación CSRF activa en cliente estricto
    csrf_client = Client(enforce_csrf_checks=True)
    resp_sin_csrf = csrf_client.post('/logout/', HTTP_HOST='127.0.0.1')
    assert resp_sin_csrf.status_code == 403
    print('[OK] Protección CSRF rechaza POST /logout/ sin token con HTTP 403')

    # 10. Verificar acceso de cajero1, cocinero1 y admin
    for usuario, permitida, denegada in [
        ('cajero1', '/facturacion/', '/pedidos/'),
        ('cocinero1', '/cocina/', '/clientes/'),
        ('admin', '/administracion/configuracion/', None),
    ]:
        c = Client()
        r = c.post('/login/', {'username': usuario, 'password': 'admin123'}, HTTP_HOST='127.0.0.1')
        assert r.status_code == 302 and r.url == '/panel/', f'Fallo login {usuario}'
        assert c.get(permitida, HTTP_HOST='127.0.0.1').status_code == 200, f'Fallo acceso permitido {usuario}'
        if denegada:
            assert c.get(denegada, HTTP_HOST='127.0.0.1').status_code == 403, f'Fallo 403 {usuario}'
    print('[OK] Roles administrador, cajero y cocinero acceden y se restringen según matriz')

    # 11. Conservar /salud/ intacto
    resp_salud = client.get('/salud/', HTTP_HOST='127.0.0.1')
    assert resp_salud.status_code == 200
    assert 'Base de datos verificada correctamente' in resp_salud.content.decode('utf-8')
    print('[OK] /salud/ conservado y operativo')

    print('=== TODAS LAS PRUEBAS DE FASE 1 PASARON ===')


if __name__ == '__main__':
    ejecutar_pruebas()
