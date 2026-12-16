"""
Pruebas de verificación de Fase 3 (Pedidos, Cocina y Facturación):
- Permisos por rol en /pedidos/, /cocina/ y /facturacion/
- Nuevo pedido usando sp_abrir_pedido + sp_agregar_item_pedido (solo platos activos)
- Cálculo de total en servidor, mesa pasa a 'ocupada', sin duplicar historial_estado_pedido
- Edición/eliminación de ítems permitida solo mientras pedido está 'pendiente'
- Bloqueo de cancelación y edición cuando el pedido sale de 'pendiente'
- Tablero de cocina (/cocina/ y /cocina/json/) con vw_pedidos_cocina y cur_pedidos_demorados
- Avance de estado por rol: cocinero (pendiente -> en_preparacion -> listo),
  mesero (listo -> entregado), rechazo por stock insuficiente sin avanzar pedido
- Facturación con cur_pedidos_sin_factura(), fn_desglose_pedido() usando iva_porcentaje,
  sp_generar_factura(), liberación de mesa y vw_facturacion_detallada
- Todas las mutaciones se ejecutan dentro de una transacción con rollback
"""

import os
import re
import sys
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'restaurante_web.settings')

import django

django.setup()

from django.db import connection, transaction
from django.test import Client

from nucleo.models import (
    DetallePedido,
    Factura,
    HistorialEstadoPedido,
    Ingrediente,
    Mesa,
    Pedido,
    Plato,
    PlatoIngrediente,
)


def _login(username: str) -> Client:
    c = Client()
    r = c.post('/login/', {'username': username, 'password': 'admin123'}, HTTP_HOST='127.0.0.1')
    assert r.status_code == 302, f'Fallo login {username}: {r.status_code}'
    return c


def _extraer_mensajes(resp) -> str:
    """Concatena los mensajes flash de la respuesta o del HTML renderizado."""
    msgs = []
    if resp.context and 'messages' in resp.context:
        msgs.extend(str(m) for m in resp.context['messages'])
    storage = resp.wsgi_request._messages if hasattr(resp, 'wsgi_request') and hasattr(resp.wsgi_request, '_messages') else None
    if storage:
        for m in storage:
            msgs.append(str(m))
    return ' | '.join(msgs)


def ejecutar_pruebas() -> None:
    print('=== PRUEBAS FASE 3 (Pedidos, Cocina y Facturación) ===')

    with transaction.atomic():
        admin_c = _login('admin')
        mesero_c = _login('mesero1')
        cocinero_c = _login('cocinero1')
        cajero_c = _login('cajero1')

        # ------------------------------------------------------------------
        # 1. PERMISOS POR ROL EN LOS 3 MÓDULOS Y PANEL
        # ------------------------------------------------------------------
        assert admin_c.get('/panel/', HTTP_HOST='127.0.0.1').status_code == 200
        assert mesero_c.get('/pedidos/', HTTP_HOST='127.0.0.1').status_code == 200
        assert cajero_c.get('/pedidos/', HTTP_HOST='127.0.0.1').status_code == 403
        assert cocinero_c.get('/pedidos/', HTTP_HOST='127.0.0.1').status_code == 403

        assert cocinero_c.get('/cocina/', HTTP_HOST='127.0.0.1').status_code == 200
        assert cocinero_c.get('/cocina/json/', HTTP_HOST='127.0.0.1').status_code == 200
        assert mesero_c.get('/cocina/', HTTP_HOST='127.0.0.1').status_code == 403
        assert cajero_c.get('/cocina/', HTTP_HOST='127.0.0.1').status_code == 403

        assert cajero_c.get('/facturacion/', HTTP_HOST='127.0.0.1').status_code == 200
        assert mesero_c.get('/facturacion/', HTTP_HOST='127.0.0.1').status_code == 403
        assert cocinero_c.get('/facturacion/', HTTP_HOST='127.0.0.1').status_code == 403

        # ------------------------------------------------------------------
        # 2. SELECTOR DE NUEVO PEDIDO SOLO MUESTRA PLATOS ACTIVOS
        # ------------------------------------------------------------------
        plato_activo = Plato.objects.filter(activo=True).order_by('id').first()
        assert plato_activo is not None, 'Debe existir al menos un plato activo.'
        plato_otro = Plato.objects.filter(activo=True).exclude(id=plato_activo.id).order_by('id').first()
        assert plato_otro is not None, 'Deben existir al menos dos platos activos.'

        # Crear un plato inactivo temporal dentro de la transacción para validar selector
        plato_inactivo = Plato.objects.create(
            categoria=plato_activo.categoria,
            nombre='Plato Inactivo Fase3',
            descripcion='Solo prueba',
            precio=Decimal('5.00'),
            activo=False,
        )
        resp_nuevo_get = mesero_c.get('/pedidos/nuevo/', HTTP_HOST='127.0.0.1')
        assert resp_nuevo_get.status_code == 200
        html_nuevo = resp_nuevo_get.content.decode('utf-8')
        assert plato_activo.nombre in html_nuevo
        assert 'Plato Inactivo Fase3' not in html_nuevo

        # Buscar una mesa libre sin pedido abierto
        mesa_libre = Mesa.objects.filter(estado='libre').order_by('numero').first()
        assert mesa_libre is not None, 'Debe existir al menos una mesa libre.'

        # Asegurar stock suficiente para platos de prueba en caso de que algún plato tenga receta
        for ing in Ingrediente.objects.all():
            if ing.stock_actual < Decimal('50.00'):
                ing.stock_actual = Decimal('100.00')
                ing.save()

        # ------------------------------------------------------------------
        # 3. ABRIR PEDIDO EN MESA (sp_abrir_pedido + sp_agregar_item_pedido)
        # ------------------------------------------------------------------
        resp_crear = mesero_c.post(
            '/pedidos/nuevo/',
            {
                'tipo': 'mesa',
                'mesa_id': str(mesa_libre.id),
                'num_comensales': '2',
                f'cant_{plato_activo.id}': '2',
                f'cant_{plato_otro.id}': '1',
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_crear.status_code == 302, f'Error creando pedido: {resp_crear.status_code}'
        assert '/pedidos/' in resp_crear.url
        pedido_id = int(resp_crear.url.strip('/').split('/')[-1])

        pedido = Pedido.objects.get(id=pedido_id)
        mesa_libre.refresh_from_db()
        assert pedido.estado == 'pendiente'
        assert pedido.tipo == 'mesa'
        assert pedido.mesa_id == mesa_libre.id
        assert mesa_libre.estado == 'ocupada', f'La mesa debía quedar ocupada, está en {mesa_libre.estado}'

        total_esperado = (plato_activo.precio * 2) + plato_otro.precio
        assert pedido.total == total_esperado, f'Total BD {pedido.total} != esperado {total_esperado}'

        # Verificar historial sin filas duplicadas al crearse
        hist_inicial = list(HistorialEstadoPedido.objects.filter(pedido_id=pedido.id))
        assert len(hist_inicial) == 1, f'Historial inicial duplicado: {len(hist_inicial)}'
        assert hist_inicial[0].estado == 'pendiente'

        # ------------------------------------------------------------------
        # 4. EDICIÓN Y ELIMINACIÓN DE ÍTEMS MIENTRAS ESTÁ PENDIENTE (RF-11)
        # ------------------------------------------------------------------
        det_primero = DetallePedido.objects.get(pedido_id=pedido.id, plato_id=plato_activo.id)
        det_segundo = DetallePedido.objects.get(pedido_id=pedido.id, plato_id=plato_otro.id)

        # Modificar cantidad de 2 -> 3
        resp_upd = mesero_c.post(
            f'/pedidos/{pedido.id}/item/{det_primero.id}/cantidad/',
            {'cantidad': '3'},
            HTTP_HOST='127.0.0.1',
        )
        assert resp_upd.status_code == 302
        det_primero.refresh_from_db()
        pedido.refresh_from_db()
        assert det_primero.cantidad == 3
        assert pedido.total == (plato_activo.precio * 3) + plato_otro.precio

        # Eliminar el segundo plato y volverlo a agregar con sp_agregar_item_pedido
        resp_del = mesero_c.post(
            f'/pedidos/{pedido.id}/item/{det_segundo.id}/eliminar/',
            {},
            HTTP_HOST='127.0.0.1',
        )
        assert resp_del.status_code == 302
        pedido.refresh_from_db()
        assert pedido.total == plato_activo.precio * 3

        resp_add = mesero_c.post(
            f'/pedidos/{pedido.id}/item/agregar/',
            {'plato_id': str(plato_otro.id), 'cantidad': '1'},
            HTTP_HOST='127.0.0.1',
        )
        assert resp_add.status_code == 302
        pedido.refresh_from_db()
        assert pedido.total == (plato_activo.precio * 3) + plato_otro.precio

        # ------------------------------------------------------------------
        # 5. TABLERO DE COCINA, JSON Y AVANCE DE ESTADOS (RF-10)
        # ------------------------------------------------------------------
        resp_json = cocinero_c.get('/cocina/json/', HTTP_HOST='127.0.0.1')
        assert resp_json.status_code == 200
        data_json = resp_json.json()
        assert data_json['ok'] is True
        ids_pendientes = [p['id'] for p in data_json['pendientes']]
        assert pedido.id in ids_pendientes, 'El pedido pendiente debe aparecer en vw_pedidos_cocina'

        # Mesero NO puede avanzar pendiente -> en_preparacion
        resp_mesero_cocina = mesero_c.post(
            f'/cocina/{pedido.id}/avanzar/',
            {},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        assert resp_mesero_cocina.status_code == 403

        # Cocinero avanza pendiente -> en_preparacion
        resp_prep = cocinero_c.post(
            f'/cocina/{pedido.id}/avanzar/',
            {},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        assert resp_prep.status_code == 200
        assert resp_prep.json()['nuevo_estado'] == 'en_preparacion'

        # En 'en_preparacion', el mesero YA NO puede editar cantidades, eliminar ni cancelar (RF-11)
        resp_upd_bloq = mesero_c.post(
            f'/pedidos/{pedido.id}/item/{det_primero.id}/cantidad/',
            {'cantidad': '5'},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        det_primero.refresh_from_db()
        assert det_primero.cantidad == 3, 'No debe permitir modificar ítems fuera de pendiente'

        resp_can_bloq = mesero_c.post(
            f'/pedidos/{pedido.id}/cancelar/',
            {},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        pedido.refresh_from_db()
        assert pedido.estado == 'en_preparacion', 'No debe permitir cancelar un pedido en preparación'
        assert 'solo puede cancelarse mientras esté pendiente' in _extraer_mensajes(resp_can_bloq).lower()

        # Cocinero avanza en_preparacion -> listo
        resp_listo = cocinero_c.post(
            f'/cocina/{pedido.id}/avanzar/',
            {},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        assert resp_listo.status_code == 200
        assert resp_listo.json()['nuevo_estado'] == 'listo'

        # Cocinero NO puede entregar (listo -> entregado)
        resp_coc_entregar = cocinero_c.post(
            f'/cocina/{pedido.id}/avanzar/',
            {},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        assert resp_coc_entregar.status_code == 403

        # Mesero marca entregado mediante /pedidos/<id>/entregar/
        resp_entregar = mesero_c.post(
            f'/pedidos/{pedido.id}/entregar/',
            {},
            HTTP_HOST='127.0.0.1',
        )
        assert resp_entregar.status_code == 302
        pedido.refresh_from_db()
        assert pedido.estado == 'entregado'

        # Historial debe tener exactamente 4 registros (1 por estado sin duplicados)
        estados_hist = list(
            HistorialEstadoPedido.objects.filter(pedido_id=pedido.id)
            .order_by('id')
            .values_list('estado', flat=True)
        )
        assert estados_hist == ['pendiente', 'en_preparacion', 'listo', 'entregado'], (
            f'Historial inesperado: {estados_hist}'
        )

        # ------------------------------------------------------------------
        # 6. FACTURACIÓN (cur_pedidos_sin_factura + fn_desglose_pedido + sp_generar_factura)
        # ------------------------------------------------------------------
        resp_fac_idx = cajero_c.get('/facturacion/', HTTP_HOST='127.0.0.1')
        assert resp_fac_idx.status_code == 200
        assert f'#{pedido.id}' in resp_fac_idx.content.decode('utf-8')

        resp_cobrar_get = cajero_c.get(f'/facturacion/cobrar/{pedido.id}/', HTTP_HOST='127.0.0.1')
        assert resp_cobrar_get.status_code == 200
        html_cobrar = resp_cobrar_get.content.decode('utf-8')
        assert 'IVA' in html_cobrar

        resp_cobrar_post = cajero_c.post(
            f'/facturacion/cobrar/{pedido.id}/',
            {'forma_pago': 'tarjeta'},
            HTTP_HOST='127.0.0.1',
        )
        assert resp_cobrar_post.status_code == 302
        factura = Factura.objects.get(pedido_id=pedido.id)
        assert factura.forma_pago == 'tarjeta'
        assert factura.total == pedido.total

        # Verificar que trg_factura_liberar_mesa liberó la mesa
        mesa_libre.refresh_from_db()
        assert mesa_libre.estado == 'libre', f'La mesa debía quedar libre tras facturar, está en {mesa_libre.estado}'

        # Verificar página detalle de factura (vw_facturacion_detallada)
        resp_fac_det = cajero_c.get(f'/facturacion/{factura.id}/', HTTP_HOST='127.0.0.1')
        assert resp_fac_det.status_code == 200
        assert f'#{factura.id}' in resp_fac_det.content.decode('utf-8')

        # ------------------------------------------------------------------
        # 7. CANCELAR PEDIDO PENDIENTE (sp_cancelar_pedido)
        # ------------------------------------------------------------------
        resp_para_cancelar = mesero_c.post(
            '/pedidos/nuevo/',
            {
                'tipo': 'mesa',
                'mesa_id': str(mesa_libre.id),
                'num_comensales': '1',
                f'cant_{plato_activo.id}': '1',
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_para_cancelar.status_code == 302
        pid_cancelar = int(resp_para_cancelar.url.strip('/').split('/')[-1])

        resp_can_ok = mesero_c.post(
            f'/pedidos/{pid_cancelar}/cancelar/',
            {},
            HTTP_HOST='127.0.0.1',
        )
        assert resp_can_ok.status_code == 302
        ped_can = Pedido.objects.get(id=pid_cancelar)
        assert ped_can.estado == 'cancelado'
        mesa_libre.refresh_from_db()
        assert mesa_libre.estado == 'libre', 'Cancelar pedido en mesa debe liberar la mesa'

        # ------------------------------------------------------------------
        # 8. RECHAZO POR STOCK INSUFICIENTE EN COCINA SIN CAMBIAR ESTADO
        # ------------------------------------------------------------------
        receta = PlatoIngrediente.objects.select_related('plato', 'ingrediente').filter(plato__activo=True).first()
        if receta is not None:
            resp_llevar = mesero_c.post(
                '/pedidos/nuevo/',
                {
                    'tipo': 'llevar',
                    'num_comensales': '1',
                    f'cant_{receta.plato_id}': '1',
                },
                HTTP_HOST='127.0.0.1',
            )
            assert resp_llevar.status_code == 302
            pid_stock = int(resp_llevar.url.strip('/').split('/')[-1])

            # Reducir stock por debajo de lo requerido para provocar fallo al iniciar preparación
            with connection.cursor() as cursor:
                cursor.execute(
                    'UPDATE ingrediente SET stock_actual = 0 WHERE id = %s;',
                    [receta.ingrediente_id],
                )

            resp_sin_stock = cocinero_c.post(
                f'/cocina/{pid_stock}/avanzar/',
                {},
                HTTP_HOST='127.0.0.1',
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
            assert resp_sin_stock.status_code == 400
            data_err = resp_sin_stock.json()
            assert data_err['ok'] is False
            assert data_err.get('codigo') == 'stock_insuficiente'
            assert 'stock' in data_err['error'].lower() or 'insuficiente' in data_err['error'].lower()
            ped_stock = Pedido.objects.get(id=pid_stock)
            assert ped_stock.estado == 'pendiente', 'El pedido debe mantenerse pendiente si falla el stock'

        # ------------------------------------------------------------------
        # 9. PRUEBAS CSRF REALES Y MANEJO DE RESPUESTAS JSON EN COCINA
        # ------------------------------------------------------------------
        # Restaurar stock para probar transiciones reales con CSRF habilitado
        for ing in Ingrediente.objects.all():
            if ing.stock_actual < Decimal('50.00'):
                ing.stock_actual = Decimal('100.00')
                ing.save()

        # Crear un pedido llevar pendiente para avanzar como cocinero con CSRF real
        resp_csrf_ped = mesero_c.post(
            '/pedidos/nuevo/',
            {
                'tipo': 'llevar',
                'num_comensales': '1',
                f'cant_{plato_activo.id}': '1',
            },
            HTTP_HOST='127.0.0.1',
        )
        assert resp_csrf_ped.status_code == 302
        pid_csrf = int(resp_csrf_ped.url.strip('/').split('/')[-1])

        # Cliente con verificación CSRF activa (como el navegador)
        coc_csrf = Client(enforce_csrf_checks=True)
        get_login = coc_csrf.get('/login/', HTTP_HOST='127.0.0.1')
        m_login = re.search(
            r'name="csrfmiddlewaretoken"\s+value="([^"]+)"',
            get_login.content.decode('utf-8'),
        )
        assert m_login is not None
        r_login_coc = coc_csrf.post(
            '/login/',
            {
                'csrfmiddlewaretoken': m_login.group(1),
                'username': 'cocinero1',
                'password': 'admin123',
            },
            HTTP_HOST='127.0.0.1',
        )
        assert r_login_coc.status_code == 302

        # Cargar /cocina/ y verificar que el selector JavaScript busca csrfmiddlewaretoken
        r_coc_html = coc_csrf.get('/cocina/', HTTP_HOST='127.0.0.1')
        assert r_coc_html.status_code == 200
        html_coc = r_coc_html.content.decode('utf-8')
        assert "input[name='csrfmiddlewaretoken']" in html_coc
        assert "input[name='csrf_token']" not in html_coc

        m_coc = re.search(
            r'id="form-csrf-cocina"[^>]*>.*?name="csrfmiddlewaretoken"\s+value="([^"]+)"',
            html_coc,
            re.S,
        )
        assert m_coc is not None, 'El formulario oculto debe exponer csrfmiddlewaretoken'
        token_coc = m_coc.group(1)

        # Petición AJAX sin token CSRF -> debe devolver JSON 403 con codigo csrf_invalido
        r_sin_csrf = coc_csrf.post(
            f'/cocina/{pid_csrf}/avanzar/',
            {},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        assert r_sin_csrf.status_code == 403
        d_csrf = r_sin_csrf.json()
        assert d_csrf['ok'] is False
        assert d_csrf.get('codigo') == 'csrf_invalido'

        # Petición AJAX con token CSRF válido: pendiente -> en_preparacion -> listo
        r_av1 = coc_csrf.post(
            f'/cocina/{pid_csrf}/avanzar/',
            {'csrfmiddlewaretoken': token_coc},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            HTTP_X_CSRFTOKEN=token_coc,
        )
        assert r_av1.status_code == 200
        assert r_av1.json()['nuevo_estado'] == 'en_preparacion'

        r_av2 = coc_csrf.post(
            f'/cocina/{pid_csrf}/avanzar/',
            {'csrfmiddlewaretoken': token_coc},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            HTTP_X_CSRFTOKEN=token_coc,
        )
        assert r_av2.status_code == 200
        assert r_av2.json()['nuevo_estado'] == 'listo'

        # Transición inválida sobre pedido ya entregado o cancelado -> HTTP 400 JSON transicion_invalida
        r_inv = coc_csrf.post(
            f'/cocina/{pid_cancelar}/avanzar/',
            {'csrfmiddlewaretoken': token_coc},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            HTTP_X_CSRFTOKEN=token_coc,
        )
        assert r_inv.status_code == 400
        assert r_inv.json().get('codigo') == 'transicion_invalida'

        # Pedido inexistente -> HTTP 404 JSON no_encontrado
        r_404 = coc_csrf.post(
            '/cocina/999999/avanzar/',
            {'csrfmiddlewaretoken': token_coc},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            HTTP_X_CSRFTOKEN=token_coc,
        )
        assert r_404.status_code == 404
        assert r_404.json().get('codigo') == 'no_encontrado'

        # Usuario sin sesión en petición AJAX -> HTTP 401 JSON sesion_expirada
        anon = Client()
        r_anon = anon.post(
            f'/cocina/{pid_csrf}/avanzar/',
            {},
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        assert r_anon.status_code == 401
        assert r_anon.json().get('codigo') == 'sesion_expirada'

        # Usuario sin permisos en AJAX /cocina/json/ -> HTTP 403 JSON permiso_denegado
        r_caj_json = cajero_c.get(
            '/cocina/json/',
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        assert r_caj_json.status_code == 403
        assert r_caj_json.json().get('codigo') == 'permiso_denegado'

        transaction.set_rollback(True)

    print('RESULTADO FASE 3: TODAS LAS PRUEBAS PASARON.')


if __name__ == '__main__':
    ejecutar_pruebas()
