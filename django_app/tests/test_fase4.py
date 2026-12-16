"""
Pruebas de verificación de Fase 4 (Administración, Configuración, Landing y Usuarios):
- Permisos estrictos solo administrador en /administracion/* y /usuarios/*
- Configuración por grupos (general, landing, contacto, apariencia, parámetros)
- Subida segura de imágenes (Pillow, PNG/JPG/WEBP <= 2 MB, borrado de archivo anterior)
- Reflejo inmediato en landing (/), login (/login/), panel (/panel/), cocina y facturación
- Autoescape de valores de configuración y validación #RRGGBB
- CRUD de tarjetas de landing_modulo (crear, editar, ordenar, ocultar/mostrar, eliminar)
- CRUD de usuarios con bcrypt (10 rondas), restablecer clave, baja lógica y ON DELETE RESTRICT
- Catálogos (ingredientes, recetas plato_ingrediente, días especiales)
"""

import io
import os
import sys
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'restaurante_web.settings')

import django

django.setup()

from PIL import Image
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client

from nucleo.configuracion import invalidar_cache_config
from nucleo.models import (
    Configuracion,
    DiaEspecial,
    Ingrediente,
    LandingModulo,
    Pedido,
    Plato,
    PlatoIngrediente,
    Rol,
    Usuario,
)


def _login(username: str, password: str = 'admin123') -> Client:
    c = Client()
    r = c.post('/login/', {'username': username, 'password': password}, HTTP_HOST='127.0.0.1')
    assert r.status_code == 302, f'Fallo login {username}: {r.status_code}'
    return c


def _crear_png_memoria() -> SimpleUploadedFile:
    buf = io.BytesIO()
    img = Image.new('RGB', (32, 32), color=(94, 75, 142))
    img.save(buf, format='PNG')
    buf.seek(0)
    return SimpleUploadedFile('logo_prueba.png', buf.read(), content_type='image/png')


def ejecutar_pruebas() -> None:
    print('=== PRUEBAS FASE 4 (Administración, Configuración y Usuarios) ===')

    archivos_temporales: list[Path] = []
    try:
        with transaction.atomic():
            admin_c = _login('admin')
            mesero_c = _login('mesero1')
            cajero_c = _login('cajero1')
            cocinero_c = _login('cocinero1')

            # --------------------------------------------------------------
            # 1. PERMISOS ESTRICTOS: SOLO ADMINISTRADOR
            # --------------------------------------------------------------
            for cli in (mesero_c, cajero_c, cocinero_c):
                assert cli.get('/administracion/configuracion/', HTTP_HOST='127.0.0.1').status_code == 403
                assert cli.get('/administracion/catalogos/', HTTP_HOST='127.0.0.1').status_code == 403
                assert cli.get('/usuarios/', HTTP_HOST='127.0.0.1').status_code == 403
                assert cli.get('/usuarios/nuevo/', HTTP_HOST='127.0.0.1').status_code == 403

            assert admin_c.get('/administracion/configuracion/', HTTP_HOST='127.0.0.1').status_code == 200
            assert admin_c.get('/administracion/catalogos/', HTTP_HOST='127.0.0.1').status_code == 200
            assert admin_c.get('/usuarios/', HTTP_HOST='127.0.0.1').status_code == 200

            # --------------------------------------------------------------
            # 2. CONFIGURACIÓN POR GRUPOS Y REFLEJO INMEDIATO + AUTOESCAPE
            # --------------------------------------------------------------
            # Grupo general: incluye prueba de autoescape (<script> no se ejecuta crudo)
            resp_gen = admin_c.post(
                '/administracion/configuracion/?tab=general',
                {
                    'grupo': 'general',
                    'cfg_nombre_restaurante': 'Bistró Central <Prueba>',
                    'cfg_eslogan': 'Sabores frescos cada día',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_gen.status_code == 302

            # Grupo apariencia: validar color inválido primero
            resp_bad_color = admin_c.post(
                '/administracion/configuracion/?tab=apariencia',
                {
                    'grupo': 'apariencia',
                    'cfg_color_primario': 'red;body{}',
                    'cfg_color_oscuro': '#401F6C',
                    'cfg_color_acento': '#955DC4',
                    'cfg_color_fondo': '#F4EDF8',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_bad_color.status_code == 200
            assert '#RRGGBB' in resp_bad_color.content.decode('utf-8')

            # Grupo apariencia válido
            resp_color = admin_c.post(
                '/administracion/configuracion/?tab=apariencia',
                {
                    'grupo': 'apariencia',
                    'cfg_color_primario': '#112233',
                    'cfg_color_oscuro': '#0A1122',
                    'cfg_color_acento': '#446688',
                    'cfg_color_fondo': '#F2F5F9',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_color.status_code == 302

            # Grupo parámetros (IVA 12%, alerta 15 min, proyección 10 días)
            resp_param = admin_c.post(
                '/administracion/configuracion/?tab=parametros',
                {
                    'grupo': 'parametros',
                    'cfg_iva_porcentaje': '12',
                    'cfg_minutos_alerta_pedido': '15',
                    'cfg_dias_proyeccion_stock': '10',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_param.status_code == 302

            # Verificar reflejo inmediato en landing, login, panel, cocina JSON y facturación
            html_landing = admin_c.get('/', HTTP_HOST='127.0.0.1').content.decode('utf-8')
            assert 'Bistró Central &lt;Prueba&gt;' in html_landing
            assert '--sgr-primario: #112233;' in html_landing
            assert 'Sabores frescos cada día' in html_landing

            html_login = Client().get('/login/', HTTP_HOST='127.0.0.1').content.decode('utf-8')
            assert 'Bistró Central &lt;Prueba&gt;' in html_login
            assert '--sgr-primario: #112233;' in html_login

            html_panel = admin_c.get('/panel/', HTTP_HOST='127.0.0.1').content.decode('utf-8')
            assert 'Bistró Central &lt;Prueba&gt;' in html_panel

            json_cocina = cocinero_c.get('/cocina/json/', HTTP_HOST='127.0.0.1').json()
            assert json_cocina['minutos_alerta'] == 15

            pedido_entregado = Pedido.objects.filter(estado='entregado', factura__isnull=True).first()
            if pedido_entregado is not None:
                html_cobro = cajero_c.get(
                    f'/facturacion/cobrar/{pedido_entregado.id}/',
                    HTTP_HOST='127.0.0.1',
                ).content.decode('utf-8')
                assert 'IVA configurado (12%)' in html_cobro

            # --------------------------------------------------------------
            # 3. SUBIDA SEGURA DE IMÁGENES (PILLOW + BORRADO ANTERIOR)
            # --------------------------------------------------------------
            # Archivo falso no válido debe ser rechazado
            falso = SimpleUploadedFile('malo.png', b'no-es-una-imagen', content_type='image/png')
            resp_bad_img = admin_c.post(
                '/administracion/configuracion/?tab=general',
                {
                    'grupo': 'general',
                    'cfg_nombre_restaurante': 'Bistró Central',
                    'cfg_eslogan': 'Sabores frescos cada día',
                    'cfg_logo': falso,
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_bad_img.status_code == 200

            # PNG real válido
            png1 = _crear_png_memoria()
            resp_img1 = admin_c.post(
                '/administracion/configuracion/?tab=general',
                {
                    'grupo': 'general',
                    'cfg_nombre_restaurante': 'Bistró Central',
                    'cfg_eslogan': 'Sabores frescos cada día',
                    'cfg_logo': png1,
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_img1.status_code == 302
            logo_rel_1 = Configuracion.objects.get(clave='logo').valor
            assert logo_rel_1.startswith('config/') and logo_rel_1.endswith('.png')
            ruta_img_1 = Path(settings.MEDIA_ROOT) / logo_rel_1
            archivos_temporales.append(ruta_img_1)
            assert ruta_img_1.is_file()

            # Verificar que /media/config/... aparece en landing y login
            html_landing_logo = Client().get('/', HTTP_HOST='127.0.0.1').content.decode('utf-8')
            assert logo_rel_1 in html_landing_logo

            # Reemplazar logo -> debe borrar ruta_img_1 del disco
            png2 = _crear_png_memoria()
            resp_img2 = admin_c.post(
                '/administracion/configuracion/?tab=general',
                {
                    'grupo': 'general',
                    'cfg_nombre_restaurante': 'Bistró Central',
                    'cfg_eslogan': 'Sabores frescos cada día',
                    'cfg_logo': png2,
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_img2.status_code == 302
            logo_rel_2 = Configuracion.objects.get(clave='logo').valor
            ruta_img_2 = Path(settings.MEDIA_ROOT) / logo_rel_2
            archivos_temporales.append(ruta_img_2)
            assert ruta_img_2.is_file()
            assert not ruta_img_1.exists(), 'La imagen anterior debía borrarse al reemplazarla'

            # --------------------------------------------------------------
            # 4. TARJETAS DE MÓDULOS DE LA LANDING (landing_modulo)
            # --------------------------------------------------------------
            resp_mod_new = admin_c.post(
                '/administracion/landing-modulos/crear/',
                {
                    'titulo': 'Módulo Prueba F4',
                    'descripcion': 'Descripción de prueba visible en portada',
                    'icono': 'bi-graph-up',
                    'orden': '99',
                    'visible': 'on',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_mod_new.status_code == 302
            mod_tmp = LandingModulo.objects.get(titulo='Módulo Prueba F4')
            assert 'Módulo Prueba F4' in Client().get('/', HTTP_HOST='127.0.0.1').content.decode('utf-8')

            # Ocultar tarjeta -> desaparece de landing
            resp_mod_vis = admin_c.post(
                f'/administracion/landing-modulos/{mod_tmp.id}/visibilidad/',
                {},
                HTTP_HOST='127.0.0.1',
            )
            assert resp_mod_vis.status_code == 302
            assert 'Módulo Prueba F4' not in Client().get('/', HTTP_HOST='127.0.0.1').content.decode('utf-8')

            # Editar tarjeta y eliminarla
            resp_mod_ed = admin_c.post(
                f'/administracion/landing-modulos/{mod_tmp.id}/editar/',
                {
                    'titulo': 'Módulo Editado F4',
                    'descripcion': 'Descripción actualizada',
                    'icono': 'bi-fire',
                    'orden': '1',
                    'visible': 'on',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_mod_ed.status_code == 302
            mod_tmp.refresh_from_db()
            assert mod_tmp.titulo == 'Módulo Editado F4'

            resp_mod_del = admin_c.post(
                f'/administracion/landing-modulos/{mod_tmp.id}/eliminar/',
                {},
                HTTP_HOST='127.0.0.1',
            )
            assert resp_mod_del.status_code == 302
            assert not LandingModulo.objects.filter(id=mod_tmp.id).exists()

            # --------------------------------------------------------------
            # 5. CRUD DE USUARIOS, BCRYPT 10 RONDAS, BAJA LÓGICA Y FK
            # --------------------------------------------------------------
            rol_mesero = Rol.objects.get(nombre='mesero')

            # Validación contraseña corta (< 8)
            resp_u_short = admin_c.post(
                '/usuarios/nuevo/',
                {
                    'nombres': 'Lucía',
                    'apellidos': 'Prueba',
                    'documento': '0987654321',
                    'telefono': '0991122334',
                    'username': 'lucia_f4',
                    'rol_id': str(rol_mesero.id),
                    'password': '123',
                    'password_confirmacion': '123',
                    'activo': 'on',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_u_short.status_code == 200
            assert not Usuario.objects.filter(username='lucia_f4').exists()

            # Alta válida
            resp_u_ok = admin_c.post(
                '/usuarios/nuevo/',
                {
                    'nombres': 'Lucía',
                    'apellidos': 'Prueba',
                    'documento': '0987654321',
                    'telefono': '0991122334',
                    'username': 'lucia_f4',
                    'rol_id': str(rol_mesero.id),
                    'password': 'ClaveSegura2026',
                    'password_confirmacion': 'ClaveSegura2026',
                    'activo': 'on',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_u_ok.status_code == 302
            u_nuevo = Usuario.objects.get(username='lucia_f4')
            assert u_nuevo.password_hash.startswith('$2b$10$') or u_nuevo.password_hash.startswith('$2a$10$')

            # Comprobar login real con la contraseña recién creada
            cli_lucia = _login('lucia_f4', 'ClaveSegura2026')
            assert cli_lucia.get('/pedidos/', HTTP_HOST='127.0.0.1').status_code == 200

            # Restablecer contraseña (10 rondas)
            resp_reset = admin_c.post(
                f'/usuarios/{u_nuevo.id}/clave/',
                {
                    'password': 'NuevaClave2026',
                    'password_confirmacion': 'NuevaClave2026',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_reset.status_code == 302
            _login('lucia_f4', 'NuevaClave2026')

            # Desactivar usuario (baja lógica) -> no puede iniciar sesión
            resp_toggle = admin_c.post(
                f'/usuarios/{u_nuevo.id}/estado/',
                {},
                HTTP_HOST='127.0.0.1',
            )
            assert resp_toggle.status_code == 302
            u_nuevo.refresh_from_db()
            assert u_nuevo.activo is False

            r_login_inactivo = Client().post(
                '/login/',
                {'username': 'lucia_f4', 'password': 'NuevaClave2026'},
                HTTP_HOST='127.0.0.1',
            )
            assert r_login_inactivo.status_code == 200
            assert 'desactivada' in r_login_inactivo.content.decode('utf-8').lower()

            # Usuario con historial (mesero1) NO se elimina (ON DELETE RESTRICT)
            mesero_obj = Usuario.objects.get(username='mesero1')
            resp_del_hist = admin_c.post(
                f'/usuarios/{mesero_obj.id}/eliminar/',
                {},
                HTTP_HOST='127.0.0.1',
                follow=True,
            )
            assert resp_del_hist.status_code == 200
            assert Usuario.objects.filter(id=mesero_obj.id).exists()

            # Usuario nuevo sin historial SÍ se elimina
            resp_del_nuevo = admin_c.post(
                f'/usuarios/{u_nuevo.id}/eliminar/',
                {},
                HTTP_HOST='127.0.0.1',
            )
            assert resp_del_nuevo.status_code == 302
            assert not Usuario.objects.filter(id=u_nuevo.id).exists()

            # --------------------------------------------------------------
            # 6. CATÁLOGOS ADMINISTRATIVOS (Ingredientes, Recetas, Días)
            # --------------------------------------------------------------
            resp_ing = admin_c.post(
                '/administracion/catalogos/ingredientes/crear/',
                {
                    'nombre': 'Azafrán F4',
                    'unidad': 'g',
                    'stock_actual': '25.00',
                    'stock_minimo': '5.00',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_ing.status_code == 302
            ing_tmp = Ingrediente.objects.get(nombre='Azafrán F4')
            plato_ref = Plato.objects.order_by('id').first()

            resp_rec = admin_c.post(
                '/administracion/catalogos/recetas/guardar/',
                {
                    'plato_id': str(plato_ref.id),
                    'ingrediente_id': str(ing_tmp.id),
                    'cantidad_por_plato': '2.50',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_rec.status_code == 302
            assert PlatoIngrediente.objects.filter(plato_id=plato_ref.id, ingrediente_id=ing_tmp.id).exists()

            # Día especial
            resp_dia = admin_c.post(
                '/administracion/catalogos/dias/crear/',
                {'fecha': '2026-12-31', 'nombre': 'Fin de año prueba'},
                HTTP_HOST='127.0.0.1',
            )
            assert resp_dia.status_code == 302
            assert DiaEspecial.objects.filter(fecha='2026-12-31').exists()

            transaction.set_rollback(True)
    finally:
        invalidar_cache_config()
        for ruta in archivos_temporales:
            if ruta.is_file():
                try:
                    ruta.unlink()
                except OSError:
                    pass

    print('RESULTADO FASE 4: TODAS LAS PRUEBAS PASARON.')


if __name__ == '__main__':
    ejecutar_pruebas()
