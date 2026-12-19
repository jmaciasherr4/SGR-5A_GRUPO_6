"""
Pruebas integrales de las mejoras del docente (Bloques A - K2) sobre SGR Restaurante.
Todas las mutaciones se ejecutan dentro de transacciones con rollback automático
para no dejar datos persistentes en PostgreSQL.
No envía correos reales: utiliza django.core.mail.backends.locmem.EmailBackend.
"""

import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'restaurante_web.settings')

import django

django.setup()

from django.core import mail
from django.db import DatabaseError, connection, transaction
from django.test import Client, override_settings
from django.utils import timezone
from psycopg.types.json import Jsonb

from nucleo.db import (
    FN_DESGLOSE_PEDIDO,
    SP_ABRIR_PEDIDO,
    SP_AGREGAR_ITEM_PEDIDO,
    SP_AVANZAR_ESTADO_PEDIDO,
    SP_CIERRE_DIARIO,
    SP_GENERAR_FACTURA,
    llamar_funcion,
    llamar_procedimiento,
)
from nucleo.models import (
    CategoriaMenu,
    CierreDiario,
    Cliente,
    Factura,
    FacturaPago,
    Ingrediente,
    Mesa,
    MovimientoInventario,
    Pedido,
    Persona,
    Plato,
    PlatoIngrediente,
    Reserva,
    Usuario,
)


def _login(username: str) -> Client:
    c = Client()
    r = c.post('/login/', {'username': username, 'password': 'admin123'}, HTTP_HOST='127.0.0.1')
    assert r.status_code == 302 and r.url == '/panel/', f'Fallo login para {username}'
    return c


def _crear_pedido_entregado(usuario_id: int, tipo: str, mesa_id: int | None, plato: Plato) -> Pedido:
    pid = llamar_procedimiento(
        SP_ABRIR_PEDIDO,
        [usuario_id, tipo, mesa_id, 2, None],
        con_retorno=True,
    )
    llamar_procedimiento(SP_AGREGAR_ITEM_PEDIDO, [pid, plato.id, 2])
    llamar_procedimiento(SP_AVANZAR_ESTADO_PEDIDO, [pid])
    llamar_procedimiento(SP_AVANZAR_ESTADO_PEDIDO, [pid])
    llamar_procedimiento(SP_AVANZAR_ESTADO_PEDIDO, [pid])
    return Pedido.objects.get(id=pid)


def ejecutar_pruebas() -> None:
    print('=== PRUEBAS MEJORAS DEL DOCENTE (Bloques A - K2) ===')

    with transaction.atomic():
        admin_c = _login('admin')
        mesero_c = _login('mesero1')
        cajero_c = _login('cajero1')
        cocinero_c = _login('cocinero1')

        plato = Plato.objects.filter(activo=True).order_by('id').first()
        assert plato is not None

        # ------------------------------------------------------------------
        # 1. PANEL OPERATIVO (A) Y ACTUALIZACIÓN PARCIAL SIN RECARGA
        # ------------------------------------------------------------------
        resp_panel_admin = admin_c.get('/panel/', HTTP_HOST='127.0.0.1')
        assert resp_panel_admin.status_code == 200
        html_panel = resp_panel_admin.content.decode('utf-8')
        assert 'panel-widgets-operativos' in html_panel

        resp_panel_cajero = cajero_c.get('/panel/', HTTP_HOST='127.0.0.1')
        html_cajero = resp_panel_cajero.content.decode('utf-8')
        assert 'Ingredientes en riesgo' not in html_cajero

        resp_panel_json = admin_c.get('/panel/alertas-json/', HTTP_HOST='127.0.0.1')
        assert resp_panel_json.status_code == 200
        assert resp_panel_json.json()['ok'] is True

        # Reservas pendientes en panel y confirmación / cancelación con volver=panel
        mesa_res = Mesa.objects.filter(estado='libre').order_by('id').first()
        cli_res = Cliente.objects.order_by('id').first()
        assert mesa_res is not None and cli_res is not None
        hoy = timezone.localdate()
        manana = hoy + timedelta(days=1)

        res_panel_r = Reserva.objects.create(
            cliente=cli_res,
            mesa=mesa_res,
            fecha=manana,
            hora_inicio='13:00',
            num_personas=2,
            estado='activa',
        )
        res_panel_cancel = Reserva.objects.create(
            cliente=cli_res,
            mesa=mesa_res,
            fecha=manana,
            hora_inicio='20:00',
            num_personas=2,
            estado='activa',
        )

        resp_panel_con_res = mesero_c.get('/panel/', HTTP_HOST='127.0.0.1')
        assert resp_panel_con_res.status_code == 200
        assert 'Reservas pendientes de atención' in resp_panel_con_res.content.decode('utf-8')

        resp_llego = mesero_c.post(
            f'/reservas/{res_panel_r.id}/asistencia/',
            {'asistio': 'si', 'volver': 'panel'},
            HTTP_HOST='127.0.0.1',
        )
        assert resp_llego.status_code == 302 and '/panel/' in resp_llego.url
        res_panel_r.refresh_from_db()
        assert res_panel_r.estado == 'cumplida'

        resp_no_llego = mesero_c.post(
            f'/reservas/{res_panel_cancel.id}/asistencia/',
            {'asistio': 'no', 'volver': 'panel'},
            HTTP_HOST='127.0.0.1',
        )
        assert resp_no_llego.status_code == 302 and '/panel/' in resp_no_llego.url
        res_panel_cancel.refresh_from_db()
        assert res_panel_cancel.estado == 'cancelada'
        print('[OK] Panel operativo por rol, endpoint JSON y asistencia de reservas desde panel')

        # ------------------------------------------------------------------
        # 2. REGLA GLOBAL: SIN REFRESCOS AUTOMÁTICOS FUERA DE COCINA Y PANEL
        # ------------------------------------------------------------------
        templates_dir = BASE_DIR / 'templates'
        js_dir = BASE_DIR / 'static' / 'js'
        for archivo in list(templates_dir.rglob('*.html')) + list(js_dir.rglob('*.js')):
            rel = archivo.relative_to(BASE_DIR).as_posix()
            txt = archivo.read_text(encoding='utf-8')
            assert 'http-equiv="refresh"' not in txt.lower(), f'Meta refresh prohibido en {rel}'
            assert 'location.reload' not in txt, f'location.reload prohibido en {rel}'
            if rel not in ('templates/pedidos/cocina.html', 'templates/nucleo/panel.html'):
                assert 'setInterval(' not in txt, f'setInterval prohibido en {rel}'
        print('[OK] Ausencia de refrescos automáticos fuera de cocina y panel verificada')

        # ------------------------------------------------------------------
        # 3. CLIENTES: CORREO VÁLIDO E INVÁLIDO
        # ------------------------------------------------------------------
        resp_cli_bad = mesero_c.post(
            '/clientes/',
            {
                'nombres': 'Prueba',
                'apellidos': 'Correo',
                'documento': '0998877661',
                'telefono': '0991112223',
                'correo': 'correo-no-valido',
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_cli_bad.status_code == 200
        assert not Persona.objects.filter(documento='0998877661').exists()

        resp_cli_ok = mesero_c.post(
            '/clientes/',
            {
                'nombres': 'Ana',
                'apellidos': 'Vega',
                'documento': '0998877662',
                'telefono': '0991112224',
                'correo': 'ana.vega@ejemplo.com',
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_cli_ok.status_code == 302
        p_ana = Persona.objects.get(documento='0998877662')
        assert p_ana.correo == 'ana.vega@ejemplo.com'
        print('[OK] Clientes: correo válido guardado e inválido rechazado')

        # ------------------------------------------------------------------
        # 4. PEDIDOS EN MESA Y PARA LLEVAR (PESTAÑAS)
        # ------------------------------------------------------------------
        assert mesero_c.get('/pedidos/?tipo=mesa', HTTP_HOST='127.0.0.1').status_code == 200
        assert mesero_c.get('/pedidos/?tipo=llevar', HTTP_HOST='127.0.0.1').status_code == 200

        usuario_mesero = Usuario.objects.get(username='mesero1')
        ped_mesa = _crear_pedido_entregado(usuario_mesero.id, 'mesa', mesa_res.id, plato)
        ped_llevar = _crear_pedido_entregado(usuario_mesero.id, 'llevar', None, plato)
        assert ped_mesa.tipo == 'mesa' and ped_mesa.mesa_id == mesa_res.id
        assert ped_llevar.tipo == 'llevar' and ped_llevar.mesa_id is None
        print('[OK] Pedidos en mesa y para llevar independientes verificados')

        # ------------------------------------------------------------------
        # 5. FACTURACIÓN: PAGO MIXTO, VALIDACIÓN DE SUMA, HISTORIAL BAJO DEMANDA Y CORREO
        # ------------------------------------------------------------------
        # Por defecto no carga facturas emitidas; con ?ver_facturas=1 sí
        html_fac_default = cajero_c.get('/facturacion/', HTTP_HOST='127.0.0.1').content.decode('utf-8')
        assert 'Ver facturas emitidas' in html_fac_default
        assert 'Pagos (detalle)' not in html_fac_default

        html_fac_hist = cajero_c.get('/facturacion/?ver_facturas=1', HTTP_HOST='127.0.0.1').content.decode('utf-8')
        assert 'Pagos (detalle)' in html_fac_hist

        # Pago mixto con suma insuficiente -> rechazado en vista y en SP
        insuf_monto = max(Decimal('0.50'), ped_mesa.total - Decimal('2.00'))
        resp_suma_bad = cajero_c.post(
            f'/facturacion/cobrar/{ped_mesa.id}/',
            {
                'pagos_forma': ['efectivo', 'tarjeta'],
                'pagos_monto': [f'{(insuf_monto / 2):.2f}', f'{(insuf_monto - (insuf_monto / 2).quantize(Decimal("0.01"))):.2f}'],
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_suma_bad.status_code == 200
        assert 'insuficiente' in resp_suma_bad.content.decode('utf-8').lower()
        assert not Factura.objects.filter(pedido_id=ped_mesa.id).exists()

        # Pago con importe excedente -> rechazado con detalle de excedente
        exc_monto = ped_mesa.total + Decimal('2.00')
        resp_suma_exc = cajero_c.post(
            f'/facturacion/cobrar/{ped_mesa.id}/',
            {
                'pagos_forma': ['efectivo'],
                'pagos_monto': [f'{exc_monto:.2f}'],
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_suma_exc.status_code == 200
        html_exc = resp_suma_exc.content.decode('utf-8')
        assert 'excedente' in html_exc.lower() and '2.00' in html_exc
        assert not Factura.objects.filter(pedido_id=ped_mesa.id).exists()

        # Líneas de pago vacías -> rechazado en servidor sin crear factura
        resp_vacio_1 = cajero_c.post(
            f'/facturacion/cobrar/{ped_mesa.id}/',
            {
                'pagos_forma': ['efectivo', 'tarjeta'],
                'pagos_monto': [f'{ped_mesa.total:.2f}', ''],
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_vacio_1.status_code == 200
        assert 'vacío' in resp_vacio_1.content.decode('utf-8').lower()
        assert not Factura.objects.filter(pedido_id=ped_mesa.id).exists()

        resp_vacio_2 = cajero_c.post(
            f'/facturacion/cobrar/{ped_mesa.id}/',
            {
                'pagos_forma': ['efectivo'],
                'pagos_monto': [''],
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_vacio_2.status_code == 200
        assert not Factura.objects.filter(pedido_id=ped_mesa.id).exists()

        # Coherencia matemática de fn_desglose_pedido y GET /facturacion/cobrar/1325/
        ped_1325 = Pedido.objects.filter(id=1325).first()
        if ped_1325 is not None and not Factura.objects.filter(pedido_id=1325).exists():
            des_1325 = llamar_funcion(FN_DESGLOSE_PEDIDO, [1325, Decimal('15')], retorna_tabla=True)[0]
            assert des_1325['subtotal'] == Decimal('18.26')
            assert des_1325['iva'] == Decimal('2.74')
            assert des_1325['total'] == Decimal('21.00')
            assert des_1325['subtotal'] + des_1325['iva'] == des_1325['total'] == ped_1325.total
            html_1325 = cajero_c.get('/facturacion/cobrar/1325/', HTTP_HOST='127.0.0.1').content.decode('utf-8')
            assert '18,26' in html_1325 or '18.26' in html_1325
            assert '2,74' in html_1325 or '2.74' in html_1325
            assert 'value="21.00"' in html_1325
            assert 'parsearMonto("21.00"' in html_1325

        # Pago mixto con forma inválida -> rechazado
        resp_forma_bad = cajero_c.post(
            f'/facturacion/cobrar/{ped_mesa.id}/',
            {
                'pagos_forma': ['cripto'],
                'pagos_monto': [f'{ped_mesa.total:.2f}'],
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_forma_bad.status_code == 200
        assert not Factura.objects.filter(pedido_id=ped_mesa.id).exists()

        # Verificación directa en PostgreSQL de sp_generar_factura rechazando suma incorrecta
        try:
            with transaction.atomic():
                llamar_procedimiento(
                    SP_GENERAR_FACTURA,
                    [ped_mesa.id, usuario_mesero.id, Jsonb([{'forma_pago': 'efectivo', 'monto': 0.50}])],
                )
            assert False, 'sp_generar_factura debió rechazar suma distinta al total'
        except DatabaseError:
            pass

        # 1) Factura pagada completamente en efectivo
        ped_efec = _crear_pedido_entregado(usuario_mesero.id, 'llevar', None, plato)
        r_efec = cajero_c.post(
            f'/facturacion/cobrar/{ped_efec.id}/',
            {'pagos_forma': ['efectivo'], 'pagos_monto': [f'{ped_efec.total:.2f}']},
            HTTP_HOST='127.0.0.1',
        )
        assert r_efec.status_code == 302
        fac_efec = Factura.objects.get(pedido_id=ped_efec.id)
        assert fac_efec.forma_pago == 'efectivo'
        assert FacturaPago.objects.filter(factura_id=fac_efec.id, forma_pago='efectivo').count() == 1

        # 2) Factura pagada con tarjeta
        ped_tarj = _crear_pedido_entregado(usuario_mesero.id, 'llevar', None, plato)
        r_tarj = cajero_c.post(
            f'/facturacion/cobrar/{ped_tarj.id}/',
            {'pagos_forma': ['tarjeta'], 'pagos_monto': [f'{ped_tarj.total:.2f}']},
            HTTP_HOST='127.0.0.1',
        )
        assert r_tarj.status_code == 302
        fac_tarj = Factura.objects.get(pedido_id=ped_tarj.id)
        assert fac_tarj.forma_pago == 'tarjeta'
        assert FacturaPago.objects.filter(factura_id=fac_tarj.id, forma_pago='tarjeta').count() == 1

        # 3) Factura pagada con dos métodos (mixto) + envío con locmem.EmailBackend y PDF adjunto
        mitad1 = (ped_mesa.total / Decimal('2')).quantize(Decimal('0.01'))
        mitad2 = ped_mesa.total - mitad1
        with override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
            mail.outbox = []
            resp_mixto_ok = cajero_c.post(
                f'/facturacion/cobrar/{ped_mesa.id}/',
                {
                    'pagos_forma': ['efectivo', 'tarjeta'],
                    'pagos_monto': [f'{mitad1:.2f}', f'{mitad2:.2f}'],
                    'correo_destino': 'cliente@ejemplo.com',
                    'enviar_comprobante_chk': '1',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_mixto_ok.status_code == 302
            assert len(mail.outbox) == 1
            msg_cobro = mail.outbox[0]
            assert 'Comprobante Factura' in msg_cobro.subject
            assert 'Subtotal (sin IVA):' in msg_cobro.body
            assert 'TOTAL FACTURADO:' in msg_cobro.body
            assert len(msg_cobro.attachments) == 1
            nombre_pdf_1, bytes_pdf_1, mime_pdf_1 = msg_cobro.attachments[0]
            assert mime_pdf_1 == 'application/pdf'
            assert bytes_pdf_1.startswith(b'%PDF-1.4') and b'%%EOF' in bytes_pdf_1

        fac_mixta = Factura.objects.get(pedido_id=ped_mesa.id)
        assert nombre_pdf_1 == f'Factura_{fac_mixta.id:06d}.pdf'
        assert fac_mixta.forma_pago == 'mixto'
        assert FacturaPago.objects.filter(factura_id=fac_mixta.id).count() == 2

        # Reenvío desde detalle de factura y verificación de impresión HTML intacta
        r_det_print = cajero_c.get(f'/facturacion/{fac_mixta.id}/', HTTP_HOST='127.0.0.1')
        assert r_det_print.status_code == 200
        assert 'window.print()' in r_det_print.content.decode('utf-8')

        with override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
            mail.outbox = []
            r_reenvio = cajero_c.post(
                f'/facturacion/{fac_mixta.id}/enviar-correo/',
                {'correo_destino': 'reenvio@ejemplo.com'},
                HTTP_HOST='127.0.0.1',
            )
            assert r_reenvio.status_code == 302
            assert len(mail.outbox) == 1
            msg_reenvio = mail.outbox[0]
            assert len(msg_reenvio.attachments) == 1
            nombre_pdf_2, bytes_pdf_2, mime_pdf_2 = msg_reenvio.attachments[0]
            assert nombre_pdf_2 == nombre_pdf_1
            assert mime_pdf_2 == 'application/pdf'
            assert bytes_pdf_2.startswith(b'%PDF-1.4')

        # 4) Factura pagada con tres métodos (efectivo + tarjeta + transferencia)
        ped_tres = _crear_pedido_entregado(usuario_mesero.id, 'llevar', None, plato)
        # Asegurar total >= 0.03 para repartir en 3 líneas positivas
        t_uno = Decimal('0.50') if ped_tres.total >= Decimal('1.50') else Decimal('0.01')
        t_dos = Decimal('0.50') if ped_tres.total >= Decimal('1.50') else Decimal('0.01')
        t_tres = ped_tres.total - t_uno - t_dos
        r_tres = cajero_c.post(
            f'/facturacion/cobrar/{ped_tres.id}/',
            {
                'pagos_forma': ['efectivo', 'tarjeta', 'transferencia'],
                'pagos_monto': [f'{t_uno:.2f}', f'{t_dos:.2f}', f'{t_tres:.2f}'],
            },
            HTTP_HOST='127.0.0.1',
        )
        assert r_tres.status_code == 302
        fac_tres = Factura.objects.get(pedido_id=ped_tres.id)
        assert fac_tres.forma_pago == 'mixto'
        assert FacturaPago.objects.filter(factura_id=fac_tres.id).count() == 3

        # Fallo de correo NO debe impedir ni revertir la factura
        with patch('facturacion.views.EmailMessage.send', side_effect=RuntimeError('SMTP caído')):
            resp_mail_fail = cajero_c.post(
                f'/facturacion/cobrar/{ped_llevar.id}/',
                {
                    'pagos_forma': ['transferencia'],
                    'pagos_monto': [f'{ped_llevar.total:.2f}'],
                    'correo_destino': 'otro@ejemplo.com',
                    'enviar_comprobante_chk': '1',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_mail_fail.status_code == 302
        assert Factura.objects.filter(pedido_id=ped_llevar.id).exists()
        print('[OK] Facturación: efectivo, tarjeta, 2 y 3 métodos, insuficiente/excedente, líneas vacías, pedido 1325 y correo')

        # ------------------------------------------------------------------
        # 6. CIERRE DIARIO CON FACTURAS Y SIN FACTURAS (sp_cierre_diario)
        # ------------------------------------------------------------------
        llamar_procedimiento(SP_CIERRE_DIARIO, [hoy])
        cierre_hoy = CierreDiario.objects.get(fecha=hoy)
        assert cierre_hoy.total_pedidos >= 2
        assert cierre_hoy.total_ventas >= fac_mixta.total

        fecha_vacia = date(2099, 1, 1)
        llamar_procedimiento(SP_CIERRE_DIARIO, [fecha_vacia])
        cierre_vacio = CierreDiario.objects.get(fecha=fecha_vacia)
        assert cierre_vacio.total_pedidos == 0
        assert cierre_vacio.total_ventas == Decimal('0.00')
        print('[OK] sp_cierre_diario verificado con facturas existentes y en fecha sin facturas')

        # ------------------------------------------------------------------
        # 7. INVENTARIO: ALTA, EDICIÓN, ELIMINACIÓN Y RECHAZO POR RELACIONES
        # ------------------------------------------------------------------
        resp_ing_crear = admin_c.post(
            '/inventario/ingrediente/crear/',
            {
                'nombre': 'Ingrediente Prueba F7',
                'unidad': 'kg',
                'stock_minimo': '2.00',
                'stock_inicial': '5.00',
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_ing_crear.status_code == 302
        ing_f7 = Ingrediente.objects.get(nombre='Ingrediente Prueba F7')
        assert ing_f7.stock_actual == Decimal('5.00')
        assert MovimientoInventario.objects.filter(ingrediente_id=ing_f7.id, tipo='entrada').exists()

        # No se puede eliminar si tiene movimientos
        resp_ing_del_block = admin_c.post(
            f'/inventario/{ing_f7.id}/eliminar/',
            {},
            HTTP_HOST='127.0.0.1',
        )
        assert resp_ing_del_block.status_code == 302
        assert Ingrediente.objects.filter(id=ing_f7.id).exists()

        # Editar sin modificar stock_actual
        admin_c.post(
            f'/inventario/{ing_f7.id}/editar/',
            {'nombre': 'Ingrediente Editado F7', 'unidad': 'lb', 'stock_minimo': '3.50'},
            HTTP_HOST='127.0.0.1',
        )
        ing_f7.refresh_from_db()
        assert ing_f7.nombre == 'Ingrediente Editado F7' and ing_f7.stock_actual == Decimal('5.00')

        # Ingrediente sin stock inicial ni relaciones sí se puede eliminar
        admin_c.post(
            '/inventario/ingrediente/crear/',
            {'nombre': 'Ingrediente Borrable F7', 'unidad': 'unid', 'stock_minimo': '1.00', 'stock_inicial': '0.00'},
            HTTP_HOST='127.0.0.1',
        )
        ing_borr = Ingrediente.objects.get(nombre='Ingrediente Borrable F7')
        admin_c.post(f'/inventario/{ing_borr.id}/eliminar/', {}, HTTP_HOST='127.0.0.1')
        assert not Ingrediente.objects.filter(id=ing_borr.id).exists()
        print('[OK] Inventario: crear (vía sp_reponer_ingrediente), editar y eliminar/bloquear')

        # ------------------------------------------------------------------
        # 8. MESAS: CRUD COMPLETO DE ZONAS Y MENÚ: CATEGORÍAS + RECETA DESDE PLATO
        # ------------------------------------------------------------------
        # Permisos por rol en /mesas/zonas/
        assert admin_c.get('/mesas/zonas/', HTTP_HOST='127.0.0.1').status_code == 200
        assert mesero_c.get('/mesas/zonas/', HTTP_HOST='127.0.0.1').status_code == 200
        assert cajero_c.get('/mesas/zonas/', HTTP_HOST='127.0.0.1').status_code == 403
        assert cocinero_c.get('/mesas/zonas/', HTTP_HOST='127.0.0.1').status_code == 403
        assert mesero_c.post('/mesas/zonas/crear/', {'nombre': 'No Permitida'}, HTTP_HOST='127.0.0.1').status_code == 403
        assert mesero_c.post('/mesas/zonas/renombrar/', {'zona_actual': 'Terraza', 'zona_nueva': 'X'}, HTTP_HOST='127.0.0.1').status_code == 403
        assert mesero_c.post('/mesas/zonas/eliminar/', {'zona_eliminar': 'Terraza'}, HTTP_HOST='127.0.0.1').status_code == 403

        # Crear zona con espacios y tildes (se normalizan espacios dobles)
        r_zona_ok = admin_c.post(
            '/mesas/zonas/crear/',
            {'nombre': '  Salón   VIP Jardín  '},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        assert r_zona_ok.status_code == 200
        html_zonas = r_zona_ok.content.decode('utf-8')
        assert 'Salón VIP Jardín' in html_zonas

        # Evitar zona vacía o duplicada por mayúsculas/minúsculas/espacios
        r_zona_vacia = admin_c.post('/mesas/zonas/crear/', {'nombre': '   '}, HTTP_HOST='127.0.0.1', follow=True)
        assert 'obligatorio' in r_zona_vacia.content.decode('utf-8').lower()
        r_zona_dup = admin_c.post('/mesas/zonas/crear/', {'nombre': 'salón   vip jardín'}, HTTP_HOST='127.0.0.1', follow=True)
        assert 'ya existe' in r_zona_dup.content.decode('utf-8').lower()
        r_zona_dup2 = admin_c.post('/mesas/zonas/crear/', {'nombre': 'terraza'}, HTTP_HOST='127.0.0.1', follow=True)
        assert 'ya existe' in r_zona_dup2.content.decode('utf-8').lower()

        # Verificar listado con mesas asociadas y búsqueda (?q=)
        html_q = admin_c.get('/mesas/zonas/?q=Jardín', HTTP_HOST='127.0.0.1').content.decode('utf-8')
        assert 'Salón VIP Jardín' in html_q
        assert 'Terraza' not in html_q
        html_cfg_param = admin_c.get('/administracion/configuracion/?tab=parametros', HTTP_HOST='127.0.0.1').content.decode('utf-8')
        assert 'zonas_mesas_catalogo' not in html_cfg_param

        # Crear zona con varias mesas asociadas, editar su nombre y validar conflicto
        Mesa.objects.create(numero=981, capacidad=4, zona='Zona Multi F8', estado='libre')
        Mesa.objects.create(numero=982, capacidad=6, zona='Zona Multi F8', estado='libre')
        admin_c.post(
            '/mesas/zonas/renombrar/',
            {'zona_actual': 'Zona Multi F8', 'zona_nueva': 'Zona Renovada F7'},
            HTTP_HOST='127.0.0.1',
        )
        assert Mesa.objects.filter(zona='Zona Renovada F7').count() == 2
        assert Mesa.objects.filter(zona='Zona Multi F8').count() == 0

        # Conflicto al renombrar hacia otra zona existente (insensible a mayúsculas)
        r_zona_conf = admin_c.post(
            '/mesas/zonas/renombrar/',
            {'zona_actual': 'Zona Renovada F7', 'zona_nueva': 'terraza'},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        assert 'ya existe' in r_zona_conf.content.decode('utf-8').lower()
        assert Mesa.objects.filter(zona='Zona Renovada F7').count() == 2

        # Intentar eliminar zona con mesas asociadas sin elegir destino -> bloqueado
        r_zona_del_blk = admin_c.post(
            '/mesas/zonas/eliminar/',
            {'zona_eliminar': 'Zona Renovada F7'},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        assert 'selecciona una zona destino' in r_zona_del_blk.content.decode('utf-8').lower()
        assert Mesa.objects.filter(zona='Zona Renovada F7').count() == 2

        # Reasignar las 2 mesas hacia 'Salón VIP Jardín' y eliminar 'Zona Renovada F7'
        r_zona_reasig = admin_c.post(
            '/mesas/zonas/eliminar/',
            {'zona_eliminar': 'Zona Renovada F7', 'zona_destino': 'Salón VIP Jardín'},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        assert 'reasignaron 2 mesa(s)' in r_zona_reasig.content.decode('utf-8').lower()
        assert Mesa.objects.filter(zona='Zona Renovada F7').count() == 0
        assert Mesa.objects.filter(zona='Salón VIP Jardín').count() == 2

        # Crear zona vacía y eliminarla de forma segura
        admin_c.post('/mesas/zonas/crear/', {'nombre': 'Zona Efímera'}, HTTP_HOST='127.0.0.1')
        assert 'Zona Efímera' in admin_c.get('/mesas/zonas/', HTTP_HOST='127.0.0.1').content.decode('utf-8')
        r_zona_del_ok = admin_c.post(
            '/mesas/zonas/eliminar/',
            {'zona_eliminar': 'Zona Efímera'},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        assert 'eliminada correctamente' in r_zona_del_ok.content.decode('utf-8').lower()
        assert 'Zona Efímera' not in admin_c.get('/mesas/zonas/', HTTP_HOST='127.0.0.1').content.decode('utf-8')

        # Categoría nueva, edición y eliminación
        admin_c.post('/menu/categorias/', {'nombre': 'Cat Prueba F7'}, HTTP_HOST='127.0.0.1')
        cat_f7 = CategoriaMenu.objects.get(nombre='Cat Prueba F7')
        admin_c.post(f'/menu/categorias/{cat_f7.id}/editar/', {'nombre': 'Cat Editada F7'}, HTTP_HOST='127.0.0.1')
        cat_f7.refresh_from_db()
        assert cat_f7.nombre == 'Cat Editada F7'
        admin_c.post(f'/menu/categorias/{cat_f7.id}/eliminar/', {}, HTTP_HOST='127.0.0.1')
        assert not CategoriaMenu.objects.filter(id=cat_f7.id).exists()

        # Receta desde plato (I)
        admin_c.post(
            f'/menu/{plato.id}/receta/guardar/',
            {'ingrediente_id': str(ing_f7.id), 'cantidad_por_plato': '0.50'},
            HTTP_HOST='127.0.0.1',
        )
        assert PlatoIngrediente.objects.filter(plato_id=plato.id, ingrediente_id=ing_f7.id).exists()
        admin_c.post(f'/menu/{plato.id}/receta/eliminar/{ing_f7.id}/', {}, HTTP_HOST='127.0.0.1')
        assert not PlatoIngrediente.objects.filter(plato_id=plato.id, ingrediente_id=ing_f7.id).exists()
        print('[OK] Mesas (CRUD completo de zonas), Categorías y Recetas desde plato verificados')

        # ------------------------------------------------------------------
        # 9. AUTOCOMPLETADO (/api/autocompletar/) Y PREDICCIONES K2
        # ------------------------------------------------------------------
        resp_ac_cli = cajero_c.get('/api/autocompletar/clientes/?q=ana', HTTP_HOST='127.0.0.1')
        assert resp_ac_cli.status_code == 200
        assert len(resp_ac_cli.json()['resultados']) >= 1

        # Cocinero no puede consultar ingredientes ni clientes por autocompletado
        assert cocinero_c.get('/api/autocompletar/clientes/?q=a', HTTP_HOST='127.0.0.1').status_code == 403
        assert cocinero_c.get('/api/autocompletar/ingredientes/?q=a', HTTP_HOST='127.0.0.1').status_code == 403

        # Predicciones K2: admin 200, resto 403
        assert admin_c.get('/reportes/predicciones/', HTTP_HOST='127.0.0.1').status_code == 200
        assert mesero_c.get('/reportes/predicciones/', HTTP_HOST='127.0.0.1').status_code == 403
        assert cajero_c.get('/reportes/predicciones/', HTTP_HOST='127.0.0.1').status_code == 403
        assert cocinero_c.get('/reportes/predicciones/', HTTP_HOST='127.0.0.1').status_code == 403
        print('[OK] Autocompletado con permisos por rol y Predicciones K2 verificados')

        transaction.set_rollback(True)

    print('RESULTADO MEJORAS DOCENTE: TODAS LAS PRUEBAS PASARON.')


if __name__ == '__main__':
    ejecutar_pruebas()
