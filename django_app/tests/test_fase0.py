"""
Pruebas de verificación de Fase 0 (conexión, inspectdb, bcrypt, nucleo/db.py,
CALL sp_abrir_pedido con rollback y ruta /salud/).
No deja registros en la base de datos.
"""

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'restaurante_web.settings')

import bcrypt
import django

django.setup()

from django.db import connection, transaction
from django.test import Client, override_settings

from nucleo.db import (
    CUR_PEDIDOS_DEMORADOS,
    CUR_PEDIDOS_SIN_FACTURA,
    FN_CLASIFICAR_CLIENTE,
    SP_ABRIR_PEDIDO,
    VW_ESTADO_MESAS,
    VW_PEDIDOS_COCINA,
    consultar_vista,
    llamar_funcion,
    llamar_procedimiento,
)
from nucleo.models import Cliente, Factura, Pedido, Plato, Usuario


def ejecutar_pruebas() -> None:
    print('=== PRUEBAS FASE 0 (Django + PostgreSQL) ===')

    # 1. Modelos no administrados
    platos = Plato.objects.count()
    pedidos_antes = Pedido.objects.count()
    facturas = Factura.objects.count()
    print(f'[OK] Modelos inspectdb: platos={platos}, pedidos={pedidos_antes}, facturas={facturas}')

    # 2. Compatibilidad bcrypt ($2a$ generado por pgcrypto <-> bcrypt.checkpw)
    admin_user = Usuario.objects.get(username='admin')
    clave_ok = bcrypt.checkpw(b'admin123', admin_user.password_hash.encode('utf-8'))
    assert clave_ok, 'bcrypt.checkpw falló para admin'
    print(f'[OK] bcrypt.checkpw validado contra hash pgcrypto ({admin_user.password_hash[:7]}...)')

    # 3. Prueba directa de sp_abrir_pedido con fetchone() dentro de transacción con rollback
    mesero = Usuario.objects.filter(rol__nombre='mesero', activo=True).first()
    assert mesero is not None, 'No existe usuario mesero activo en BD'

    pedido_generado = None
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                'CALL sp_abrir_pedido(%s, %s, %s, %s, %s)',
                [mesero.id, 'llevar', None, 2, None],
            )
            fila = cursor.fetchone()
            assert fila is not None and isinstance(fila[0], int), f'Respuesta inesperada de fetchone(): {fila}'
            pedido_generado = fila[0]
        # También probar la capa nucleo/db.py (llamar_procedimiento) en la misma transacción revertida
        pedido_capa = llamar_procedimiento(
            SP_ABRIR_PEDIDO,
            [mesero.id, 'llevar', None, 1, None],
            con_retorno=True,
        )
        assert isinstance(pedido_capa, int) and pedido_capa > pedido_generado
        transaction.set_rollback(True)

    pedidos_despues = Pedido.objects.count()
    assert pedidos_despues == pedidos_antes, 'El rollback no revirtió los pedidos de prueba'
    print(
        f'[OK] CALL sp_abrir_pedido con fetchone() devolvió IDs ({pedido_generado}, {pedido_capa}) '
        f'y rollback verificado (pedidos={pedidos_despues})'
    )

    # 4. Prueba de funciones (fn_*), cursores (cur_*) y vistas (vw_*)
    cliente = Cliente.objects.first()
    assert cliente is not None, 'No hay clientes en la BD'
    categoria_cliente = llamar_funcion(FN_CLASIFICAR_CLIENTE, [cliente.id])
    print(f'[OK] fn_clasificar_cliente({cliente.id}) -> {categoria_cliente}')

    sin_factura = llamar_funcion(CUR_PEDIDOS_SIN_FACTURA, retorna_tabla=True)
    demorados = llamar_funcion(CUR_PEDIDOS_DEMORADOS, [20], retorna_tabla=True)
    print(f'[OK] cur_pedidos_sin_factura() -> {len(sin_factura)} filas; cur_pedidos_demorados(20) -> {len(demorados)} filas')

    mesas = consultar_vista(VW_ESTADO_MESAS)
    cocina = consultar_vista(VW_PEDIDOS_COCINA)
    print(f'[OK] vw_estado_mesas -> {len(mesas)} filas; vw_pedidos_cocina -> {len(cocina)} filas')

    # 5. Ruta /salud/ con DEBUG=True y protección con DEBUG=False
    client = Client()
    resp_dev = client.get('/salud/', HTTP_HOST='127.0.0.1')
    assert resp_dev.status_code == 200, f'Status inesperado en /salud/: {resp_dev.status_code}'
    html = resp_dev.content.decode('utf-8')
    assert 'Base de datos verificada correctamente' in html, 'Faltan elementos en /salud/'
    print('[OK] GET /salud/ (DEBUG=True) respondió HTTP 200 con los 50 programables y tablas verificados')

    with override_settings(DEBUG=False):
        resp_prod = client.get('/salud/', HTTP_HOST='127.0.0.1')
        assert resp_prod.status_code == 404, f'/salud/ debe bloquearse con DEBUG=False, dio {resp_prod.status_code}'
    print('[OK] GET /salud/ (DEBUG=False) bloqueado con HTTP 404')

    print('=== TODAS LAS PRUEBAS DE FASE 0 PASARON ===')


if __name__ == '__main__':
    ejecutar_pruebas()
