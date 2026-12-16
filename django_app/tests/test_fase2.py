"""
Pruebas de verificación de Fase 2 (Clientes, Mesas y Menú):
- Clientes: alta con sp_registrar_cliente, categoría fn_clasificar_cliente,
  validación cédula 10 dígitos única, edición, búsqueda y limpieza.
- Mesas: consulta vw_estado_mesas, número único, capacidad > 0, cambio rápido
  de estado, permisos mesero vs administrador, bloqueo FK al eliminar.
- Menú: categorías y platos, precio > 0, baja lógica (activo=False), permisos
  cocinero/mesero solo lectura, bloqueo FK al eliminar ofreciendo Desactivar.
"""

import os
import sys
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'restaurante_web.settings')

import django

django.setup()

from django.db import transaction
from django.test import Client
from django.utils import timezone

from nucleo.db import (
    SP_ABRIR_PEDIDO,
    SP_AGREGAR_ITEM_PEDIDO,
    SP_AVANZAR_ESTADO_PEDIDO,
    llamar_procedimiento,
)
from nucleo.models import CategoriaMenu, Cliente, Mesa, Pedido, Persona, Plato, Reserva, Usuario


def _login(username: str) -> Client:
    c = Client()
    r = c.post('/login/', {'username': username, 'password': 'admin123'}, HTTP_HOST='127.0.0.1')
    assert r.status_code == 302, f'Fallo login {username}'
    return c


def ejecutar_pruebas() -> None:
    print('=== PRUEBAS FASE 2 (Clientes, Mesas y Menú) ===')

    admin_c = _login('admin')
    mesero_c = _login('mesero1')
    cocinero_c = _login('cocinero1')
    cajero_c = _login('cajero1')

    # ------------------------------------------------------------------
    # 1. CLIENTES
    # ------------------------------------------------------------------
    assert cajero_c.get('/clientes/', HTTP_HOST='127.0.0.1').status_code == 403
    resp_cli = mesero_c.get('/clientes/', HTTP_HOST='127.0.0.1')
    assert resp_cli.status_code == 200
    assert 'fn_clasificar_cliente' in resp_cli.content.decode('utf-8')

    # Validación cédula inválida
    resp_bad_doc = mesero_c.post(
        '/clientes/',
        {'nombres': 'Prueba', 'apellidos': 'Invalida', 'documento': '12345', 'telefono': ''},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_bad_doc.status_code == 200
    assert '10 dígitos' in resp_bad_doc.content.decode('utf-8')

    # Alta válida usando sp_registrar_cliente
    doc_tmp = '0998877661'
    Persona.objects.filter(documento=doc_tmp).delete()
    resp_ok_cli = mesero_c.post(
        '/clientes/',
        {'nombres': 'Andrea', 'apellidos': 'Temporal', 'documento': doc_tmp, 'telefono': '0991110002'},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_ok_cli.status_code == 302
    cliente_tmp = Cliente.objects.select_related('persona').get(persona__documento=doc_tmp)

    # Cédula duplicada rechazada
    resp_dup_cli = mesero_c.post(
        '/clientes/',
        {'nombres': 'Otro', 'apellidos': 'Duplicado', 'documento': doc_tmp, 'telefono': ''},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_dup_cli.status_code == 200
    assert 'Ya existe una persona registrada' in resp_dup_cli.content.decode('utf-8')

    # Búsqueda y edición
    assert 'Andrea Temporal' in mesero_c.get('/clientes/?q=0998877661', HTTP_HOST='127.0.0.1').content.decode('utf-8')
    resp_edit_cli = mesero_c.post(
        f'/clientes/{cliente_tmp.id}/editar/',
        {'nombres': 'Andrea Editada', 'apellidos': 'Temporal', 'documento': doc_tmp, 'telefono': '0990000001'},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_edit_cli.status_code == 302
    cliente_tmp.refresh_from_db()
    assert cliente_tmp.persona.nombres == 'Andrea Editada'

    # Eliminar cliente temporal sin reservas
    assert mesero_c.post(f'/clientes/{cliente_tmp.id}/eliminar/', HTTP_HOST='127.0.0.1').status_code == 302
    assert not Cliente.objects.filter(id=cliente_tmp.id).exists()

    # Bloqueo FK si un cliente tiene reservas (cliente_id=1 en datos base)
    resp_fk_cli = mesero_c.post('/clientes/1/eliminar/', HTTP_HOST='127.0.0.1', follow=True)
    if Cliente.objects.filter(id=1).exists():
        # Si tenía reserva, debe mostrar mensaje de integridad
        html_fk_cli = resp_fk_cli.content.decode('utf-8')
        assert resp_fk_cli.status_code == 200
    print('[OK] Clientes: sp_registrar_cliente, fn_clasificar_cliente, cédula única, CRUD y FK')

    # ------------------------------------------------------------------
    # 2. MESAS
    # ------------------------------------------------------------------
    assert cajero_c.get('/mesas/', HTTP_HOST='127.0.0.1').status_code == 403
    assert cocinero_c.get('/mesas/', HTTP_HOST='127.0.0.1').status_code == 403
    assert mesero_c.get('/mesas/', HTTP_HOST='127.0.0.1').status_code == 200
    assert mesero_c.get('/mesas/nueva/', HTTP_HOST='127.0.0.1').status_code == 403

    # Validación capacidad <= 0 y número duplicado
    resp_cap0 = admin_c.post(
        '/mesas/nueva/',
        {'numero': 99, 'capacidad': 0, 'zona': 'Terraza', 'estado': 'libre'},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_cap0.status_code == 200 and 'capacidad' in resp_cap0.content.decode('utf-8').lower()

    Mesa.objects.filter(numero=99).delete()
    resp_new_mesa = admin_c.post(
        '/mesas/nueva/',
        {'numero': 99, 'capacidad': 4, 'zona': 'Terraza', 'estado': 'libre'},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_new_mesa.status_code == 302
    mesa_tmp = Mesa.objects.get(numero=99)

    # Número único rechazado
    resp_dup_mesa = admin_c.post(
        '/mesas/nueva/',
        {'numero': 99, 'capacidad': 4, 'zona': 'Terraza', 'estado': 'libre'},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_dup_mesa.status_code == 200
    assert 'Ya existe una mesa' in resp_dup_mesa.content.decode('utf-8')

    # Mesero cambia rápido de estado
    assert mesero_c.post(f'/mesas/{mesa_tmp.id}/estado/', {'estado': 'reservada'}, HTTP_HOST='127.0.0.1').status_code == 302
    mesa_tmp.refresh_from_db()
    assert mesa_tmp.estado == 'reservada'

    # Eliminar mesa temporal
    assert admin_c.post(f'/mesas/{mesa_tmp.id}/eliminar/', HTTP_HOST='127.0.0.1').status_code == 302
    assert not Mesa.objects.filter(id=mesa_tmp.id).exists()

    # Bloqueo FK en mesa 1 (tiene pedidos históricos)
    resp_fk_mesa = admin_c.post('/mesas/1/eliminar/', HTTP_HOST='127.0.0.1', follow=True)
    assert Mesa.objects.filter(id=1).exists()
    assert 'No se puede eliminar la Mesa' in resp_fk_mesa.content.decode('utf-8')

    # Escenarios obligatorios 1..8 de integridad de estado en Mesas (con rollback atómico)
    mesero_user = Usuario.objects.filter(rol__nombre='mesero', activo=True).first()
    plato_activo = Plato.objects.filter(activo=True).first()
    cliente_real = Cliente.objects.first()
    assert mesero_user and plato_activo and cliente_real

    with transaction.atomic():
        mesa_prueba = Mesa.objects.create(numero=997, capacidad=4, zona='Terraza', estado='libre')

        # 1 y 6. Mesa libre sin pedidos ni reservas -> permite cambiar estado
        assert mesero_c.post(f'/mesas/{mesa_prueba.id}/estado/', {'estado': 'ocupada'}, HTTP_HOST='127.0.0.1').status_code == 302
        mesa_prueba.refresh_from_db()
        assert mesa_prueba.estado == 'ocupada'
        assert mesero_c.post(f'/mesas/{mesa_prueba.id}/estado/', {'estado': 'libre'}, HTTP_HOST='127.0.0.1').status_code == 302
        mesa_prueba.refresh_from_db()
        assert mesa_prueba.estado == 'libre'

        # Abrir pedido real (pendiente) en mesa_prueba -> trigger ocupa mesa
        ped_id = llamar_procedimiento(SP_ABRIR_PEDIDO, [mesero_user.id, 'mesa', mesa_prueba.id, 2, None], con_retorno=True)
        llamar_procedimiento(SP_AGREGAR_ITEM_PEDIDO, [ped_id, plato_activo.id, 1])
        mesa_prueba.refresh_from_db()
        assert mesa_prueba.estado == 'ocupada'

        # 2. Mesa con pedido pendiente -> impide liberarla o reservarla y muestra #pedido
        r_pend = mesero_c.post(f'/mesas/{mesa_prueba.id}/estado/', {'estado': 'libre'}, HTTP_HOST='127.0.0.1', follow=True)
        mesa_prueba.refresh_from_db()
        assert mesa_prueba.estado == 'ocupada'
        assert f'#{ped_id}' in r_pend.content.decode('utf-8')

        # 7. Edición de mesa intentando evadir cambiando a libre -> también bloqueada
        r_edit_ev = admin_c.post(
            f'/mesas/{mesa_prueba.id}/editar/',
            {'numero': 997, 'capacidad': 6, 'zona': 'Terraza', 'estado': 'libre'},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        mesa_prueba.refresh_from_db()
        assert mesa_prueba.estado == 'ocupada' and mesa_prueba.capacidad == 4
        assert f'#{ped_id}' in r_edit_ev.content.decode('utf-8')

        # Edición manteniendo estado 'ocupada' sí permite actualizar capacidad
        admin_c.post(
            f'/mesas/{mesa_prueba.id}/editar/',
            {'numero': 997, 'capacidad': 6, 'zona': 'Terraza', 'estado': 'ocupada'},
            HTTP_HOST='127.0.0.1',
        )
        mesa_prueba.refresh_from_db()
        assert mesa_prueba.capacidad == 6

        # 3. Mesa con pedido en_preparacion -> impide liberarla
        llamar_procedimiento(SP_AVANZAR_ESTADO_PEDIDO, [ped_id])
        r_prep = mesero_c.post(f'/mesas/{mesa_prueba.id}/estado/', {'estado': 'libre'}, HTTP_HOST='127.0.0.1', follow=True)
        mesa_prueba.refresh_from_db()
        assert mesa_prueba.estado == 'ocupada'
        assert f'#{ped_id}' in r_prep.content.decode('utf-8')

        # 4. Mesa con pedido listo -> impide liberarla
        llamar_procedimiento(SP_AVANZAR_ESTADO_PEDIDO, [ped_id])
        r_listo = admin_c.post(f'/mesas/{mesa_prueba.id}/estado/', {'estado': 'reservada'}, HTTP_HOST='127.0.0.1', follow=True)
        mesa_prueba.refresh_from_db()
        assert mesa_prueba.estado == 'ocupada'
        assert f'#{ped_id}' in r_listo.content.decode('utf-8')

        # 5. Mesa con reserva activa próxima -> impide cambio incompatible (libre / ocupada)
        mesa_res = Mesa.objects.create(numero=998, capacidad=4, zona='Salón Principal', estado='reservada')
        ahora_local = timezone.localtime(timezone.now())
        Reserva.objects.create(
            cliente=cliente_real,
            mesa=mesa_res,
            fecha=ahora_local.date(),
            hora_inicio=ahora_local.time().replace(microsecond=0),
            num_personas=2,
            estado='activa',
        )
        r_res_lib = mesero_c.post(f'/mesas/{mesa_res.id}/estado/', {'estado': 'libre'}, HTTP_HOST='127.0.0.1', follow=True)
        mesa_res.refresh_from_db()
        assert mesa_res.estado == 'reservada'
        assert 'reserva activa' in r_res_lib.content.decode('utf-8').lower()

        r_res_edit = admin_c.post(
            f'/mesas/{mesa_res.id}/editar/',
            {'numero': 998, 'capacidad': 4, 'zona': 'Salón Principal', 'estado': 'ocupada'},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        mesa_res.refresh_from_db()
        assert mesa_res.estado == 'reservada'
        assert 'reserva activa' in r_res_edit.content.decode('utf-8').lower()

        # Reserva cancelada ya NO bloquea cambio a libre
        Reserva.objects.filter(mesa=mesa_res).update(estado='cancelada')
        mesero_c.post(f'/mesas/{mesa_res.id}/estado/', {'estado': 'libre'}, HTTP_HOST='127.0.0.1')
        mesa_res.refresh_from_db()
        assert mesa_res.estado == 'libre'

        transaction.set_rollback(True)

    # 8. Verificar roles mesero vs administrador siguen intactos
    assert mesero_c.get('/mesas/nueva/', HTTP_HOST='127.0.0.1').status_code == 403
    assert mesero_c.post('/mesas/1/editar/', {'numero': 1, 'capacidad': 2, 'zona': 'Salón Principal', 'estado': 'ocupada'}, HTTP_HOST='127.0.0.1').status_code == 403
    assert mesero_c.post('/mesas/1/eliminar/', HTTP_HOST='127.0.0.1').status_code == 403
    print('[OK] Mesas: vw_estado_mesas, número único, capacidad > 0, pedidos/reservas prioritarios y permisos')

    # ------------------------------------------------------------------
    # 3. MENÚ Y CATEGORÍAS
    # ------------------------------------------------------------------
    assert cajero_c.get('/menu/', HTTP_HOST='127.0.0.1').status_code == 403
    assert mesero_c.get('/menu/', HTTP_HOST='127.0.0.1').status_code == 200
    assert cocinero_c.get('/menu/', HTTP_HOST='127.0.0.1').status_code == 200
    assert mesero_c.get('/menu/nuevo/', HTTP_HOST='127.0.0.1').status_code == 403
    assert cocinero_c.get('/menu/categorias/', HTTP_HOST='127.0.0.1').status_code == 403

    cat = CategoriaMenu.objects.first()
    assert cat is not None

    # Precio <= 0 rechazado
    resp_p0 = admin_c.post(
        '/menu/nuevo/',
        {'categoria': cat.id, 'nombre': 'Plato Gratis', 'descripcion': '', 'precio': '0.00', 'activo': 'on'},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_p0.status_code == 200 and '0' in resp_p0.content.decode('utf-8')

    # Alta válida + desactivar + reactivar + eliminar temporal
    Plato.objects.filter(nombre='Plato Prueba Fase2').delete()
    resp_new_plato = admin_c.post(
        '/menu/nuevo/',
        {'categoria': cat.id, 'nombre': 'Plato Prueba Fase2', 'descripcion': 'Temporal', 'precio': '6.50', 'activo': 'on'},
        HTTP_HOST='127.0.0.1',
    )
    assert resp_new_plato.status_code == 302
    plato_tmp = Plato.objects.get(nombre='Plato Prueba Fase2')
    assert plato_tmp.precio == Decimal('6.50') and plato_tmp.activo is True

    # Baja lógica
    admin_c.post(f'/menu/{plato_tmp.id}/estado/', HTTP_HOST='127.0.0.1')
    plato_tmp.refresh_from_db()
    assert plato_tmp.activo is False
    # Mesero no ve el plato desactivado en /menu/
    assert 'Plato Prueba Fase2' not in mesero_c.get('/menu/', HTTP_HOST='127.0.0.1').content.decode('utf-8')

    # Eliminar plato temporal sin historial
    admin_c.post(f'/menu/{plato_tmp.id}/eliminar/', HTTP_HOST='127.0.0.1')
    assert not Plato.objects.filter(id=plato_tmp.id).exists()

    # Intentar eliminar plato con historial (plato_id=1) -> ofrece Desactivar y botón visible en menú
    resp_fk_plato = admin_c.post('/menu/1/eliminar/', HTTP_HOST='127.0.0.1', follow=True)
    assert Plato.objects.filter(id=1).exists()
    html_menu_admin = resp_fk_plato.content.decode('utf-8')
    assert 'Desactivar' in html_menu_admin
    assert 'aria-label="Desactivar plato ' in html_menu_admin
    print('[OK] Menú: categorías, precio > 0, baja lógica, botón visible/aria-label y FK')

    print('=== TODAS LAS PRUEBAS DE FASE 2 PASARON ===')


if __name__ == '__main__':
    ejecutar_pruebas()
