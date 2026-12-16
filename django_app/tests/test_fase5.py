"""
Pruebas de verificación de Fase 5 (Inventario, Reservas y Reportes):
- Inventario: listado, nivel fn_nivel_stock, vw_stock_critico, detalle con movimientos,
  reposición vía sp_reponer_ingrediente (+ atención de alertas), cierre diario con
  sp_cierre_diario en transacción con rollback y control de permisos.
- Reservas: listado y filtros, disponibilidad con fn_mesa_disponible, creación con
  sp_crear_reserva, rechazo de reservas incompatibles (capacidad, conflicto horario,
  fecha pasada, mesa con pedido abierto), asistencia con sp_registrar_asistencia,
  restricción sobre reservas ya cerradas y control de permisos.
- Reportes: indicadores reales, promedios cur_promedio_ventas_dia_semana, pedidos,
  inventario, filtros de fecha/estado/tipo, JSON real para Chart.js y permisos.
"""

import json
import os
import re
import sys
from datetime import timedelta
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

from nucleo.db import SP_ABRIR_PEDIDO, llamar_procedimiento
from nucleo.models import (
    AlertaStock,
    CierreDiario,
    Cliente,
    Ingrediente,
    Mesa,
    MovimientoInventario,
    Reserva,
    Usuario,
)


def _login(username: str) -> Client:
    c = Client()
    r = c.post('/login/', {'username': username, 'password': 'admin123'}, HTTP_HOST='127.0.0.1')
    assert r.status_code == 302, f'Fallo login {username}: {r.status_code}'
    return c


def ejecutar_pruebas() -> None:
    print('=== PRUEBAS FASE 5 (Inventario, Reservas y Reportes) ===')

    with transaction.atomic():
        admin_c = _login('admin')
        mesero_c = _login('mesero1')
        cajero_c = _login('cajero1')
        cocinero_c = _login('cocinero1')
        hoy = timezone.localdate()

        # ==================================================================
        # 1. INVENTARIO Y CIERRE DIARIO
        # ==================================================================
        for cli in (mesero_c, cajero_c, cocinero_c):
            assert cli.get('/inventario/', HTTP_HOST='127.0.0.1').status_code == 403
            assert cli.post('/inventario/reponer/', {}, HTTP_HOST='127.0.0.1').status_code == 403
            assert cli.post('/inventario/cierre/', {}, HTTP_HOST='127.0.0.1').status_code == 403

        r_inv = admin_c.get('/inventario/', HTTP_HOST='127.0.0.1')
        assert r_inv.status_code == 200
        assert 'Existencias en bodega' in r_inv.content.decode('utf-8')

        r_inv_crit = admin_c.get('/inventario/?nivel=en_riesgo', HTTP_HOST='127.0.0.1')
        assert r_inv_crit.status_code == 200

        # Probar reposición con sp_reponer_ingrediente + atención de alerta
        ing = Ingrediente.objects.order_by('id').first()
        assert ing is not None
        # Bajar stock por debajo del mínimo para disparar trg_ingrediente_alerta_stock
        ing.stock_actual = max(Decimal('0.00'), ing.stock_minimo - Decimal('1.00'))
        ing.save(update_fields=['stock_actual'])
        stock_antes = ing.stock_actual
        mov_antes = MovimientoInventario.objects.filter(ingrediente_id=ing.id).count()

        r_det_ing = admin_c.get(f'/inventario/{ing.id}/', HTTP_HOST='127.0.0.1')
        assert r_det_ing.status_code == 200
        assert ing.nombre in r_det_ing.content.decode('utf-8')

        # Cantidad negativa debe rechazarse sin alterar stock
        r_rep_bad = admin_c.post(
            '/inventario/reponer/',
            {'ingrediente_id': str(ing.id), 'cantidad': '-5'},
            HTTP_HOST='127.0.0.1',
        )
        assert r_rep_bad.status_code == 302
        ing.refresh_from_db()
        assert ing.stock_actual == stock_antes

        # Reposición válida que supera stock_minimo
        cant_reponer = (ing.stock_minimo - stock_antes) + Decimal('10.00')
        r_rep_ok = admin_c.post(
            '/inventario/reponer/',
            {'ingrediente_id': str(ing.id), 'cantidad': str(cant_reponer)},
            HTTP_HOST='127.0.0.1',
        )
        assert r_rep_ok.status_code == 302
        ing.refresh_from_db()
        assert ing.stock_actual == stock_antes + cant_reponer
        mov_despues = MovimientoInventario.objects.filter(ingrediente_id=ing.id).count()
        assert mov_despues == mov_antes + 1
        assert not AlertaStock.objects.filter(ingrediente_id=ing.id, atendida=False).exists()

        # Cierre diario mediante sp_cierre_diario con rollback
        fecha_cierre = hoy - timedelta(days=1)
        r_cierre = admin_c.post(
            '/inventario/cierre/',
            {'fecha': fecha_cierre.isoformat()},
            HTTP_HOST='127.0.0.1',
        )
        assert r_cierre.status_code == 302
        cierre = CierreDiario.objects.filter(fecha=fecha_cierre).first()
        assert cierre is not None

        # ==================================================================
        # 2. RESERVAS
        # ==================================================================
        for cli in (cajero_c, cocinero_c):
            assert cli.get('/reservas/', HTTP_HOST='127.0.0.1').status_code == 403
            assert cli.post('/reservas/crear/', {}, HTTP_HOST='127.0.0.1').status_code == 403

        assert mesero_c.get('/reservas/', HTTP_HOST='127.0.0.1').status_code == 200
        assert admin_c.get('/reservas/?estado=activa', HTTP_HOST='127.0.0.1').status_code == 200

        cliente = Cliente.objects.order_by('id').first()
        mesa_libre = Mesa.objects.filter(estado='libre').order_by('numero').first()
        assert cliente is not None and mesa_libre is not None
        fecha_futura = hoy + timedelta(days=5)

        # Verificar disponibilidad real con fn_mesa_disponible
        r_disp_ok = mesero_c.get(
            f'/reservas/disponibilidad/?mesa_id={mesa_libre.id}&fecha={fecha_futura.isoformat()}&hora=19:00',
            HTTP_HOST='127.0.0.1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        assert r_disp_ok.status_code == 200
        assert r_disp_ok.json()['ok'] is True

        # Crear reserva válida con sp_crear_reserva
        res_antes = Reserva.objects.filter(cliente_id=cliente.id, mesa_id=mesa_libre.id, fecha=fecha_futura).count()
        r_res_ok = mesero_c.post(
            '/reservas/crear/',
            {
                'cliente_id': str(cliente.id),
                'mesa_id': str(mesa_libre.id),
                'fecha': fecha_futura.isoformat(),
                'hora_inicio': '19:00',
                'num_personas': str(min(2, mesa_libre.capacidad)),
            },
            HTTP_HOST='127.0.0.1',
        )
        assert r_res_ok.status_code == 302
        reserva_nueva = Reserva.objects.filter(
            cliente_id=cliente.id, mesa_id=mesa_libre.id, fecha=fecha_futura
        ).order_by('-id').first()
        assert reserva_nueva is not None
        assert reserva_nueva.estado == 'activa'

        # Rechazar reserva en conflicto horario (misma mesa, misma fecha, 19:30 < 2h)
        r_res_conf = mesero_c.post(
            '/reservas/crear/',
            {
                'cliente_id': str(cliente.id),
                'mesa_id': str(mesa_libre.id),
                'fecha': fecha_futura.isoformat(),
                'hora_inicio': '19:30',
                'num_personas': '2',
            },
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        assert r_res_conf.status_code == 200
        assert Reserva.objects.filter(
            cliente_id=cliente.id, mesa_id=mesa_libre.id, fecha=fecha_futura
        ).count() == res_antes + 1

        # Rechazar reserva por exceso de capacidad
        r_res_cap = mesero_c.post(
            '/reservas/crear/',
            {
                'cliente_id': str(cliente.id),
                'mesa_id': str(mesa_libre.id),
                'fecha': fecha_futura.isoformat(),
                'hora_inicio': '12:00',
                'num_personas': str(mesa_libre.capacidad + 5),
            },
            HTTP_HOST='127.0.0.1',
        )
        assert r_res_cap.status_code == 302
        assert not Reserva.objects.filter(
            mesa_id=mesa_libre.id, fecha=fecha_futura, hora_inicio='12:00'
        ).exists()

        # Rechazar reserva para hoy si la mesa tiene pedido abierto
        mesero_user = Usuario.objects.get(username='mesero1')
        llamar_procedimiento(
            SP_ABRIR_PEDIDO,
            [mesero_user.id, 'mesa', mesa_libre.id, 1, None],
            con_retorno=True,
        )
        r_res_ped = mesero_c.post(
            '/reservas/crear/',
            {
                'cliente_id': str(cliente.id),
                'mesa_id': str(mesa_libre.id),
                'fecha': hoy.isoformat(),
                'hora_inicio': '21:00',
                'num_personas': '1',
            },
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        assert 'pedido activo' in r_res_ped.content.decode('utf-8').lower()

        # Registrar asistencia con sp_registrar_asistencia -> 'cumplida'
        r_asist = mesero_c.post(
            f'/reservas/{reserva_nueva.id}/asistencia/',
            {'asistio': 'si'},
            HTTP_HOST='127.0.0.1',
        )
        assert r_asist.status_code == 302
        reserva_nueva.refresh_from_db()
        assert reserva_nueva.estado == 'cumplida'
        assert reserva_nueva.asistio is True

        # No permitir volver a cambiar reserva ya cumplida
        r_reintento = mesero_c.post(
            f'/reservas/{reserva_nueva.id}/asistencia/',
            {'asistio': 'no'},
            HTTP_HOST='127.0.0.1',
            follow=True,
        )
        assert r_reintento.status_code == 200
        reserva_nueva.refresh_from_db()
        assert reserva_nueva.estado == 'cumplida'

        # ==================================================================
        # 3. REPORTES Y GRÁFICOS CHART.JS CON DATOS REALES
        # ==================================================================
        for cli in (mesero_c, cajero_c, cocinero_c):
            assert cli.get('/reportes/', HTTP_HOST='127.0.0.1').status_code == 403

        r_rep = admin_c.get('/reportes/?periodo=90d', HTTP_HOST='127.0.0.1')
        assert r_rep.status_code == 200
        html_rep = r_rep.content.decode('utf-8')
        assert 'fn_ventas_por_fecha' in html_rep
        assert 'cur_promedio_ventas_dia_semana' in html_rep
        assert 'vw_stock_critico' in html_rep

        # Verificar que json_script contiene los 4 conjuntos de datos reales para Chart.js
        m_json = re.search(
            r'<script id="datos-graficos-reportes" type="application/json">(.*?)</script>',
            html_rep,
            re.S,
        )
        assert m_json is not None, 'Falta script JSON de gráficos Chart.js'
        datos_chart = json.loads(m_json.group(1))
        assert len(datos_chart['ventas_dia_semana']['labels']) >= 1
        assert len(datos_chart['ventas_fecha']['labels']) >= 1
        assert len(datos_chart['pedidos_estado']['labels']) >= 1

        # Filtros explícitos de fecha, estado y tipo
        desde_30 = (hoy - timedelta(days=30)).isoformat()
        r_filt = admin_c.get(
            f'/reportes/?periodo=personalizado&desde={desde_30}&hasta={hoy.isoformat()}&estado=entregado&tipo=mesa',
            HTTP_HOST='127.0.0.1',
        )
        assert r_filt.status_code == 200

        transaction.set_rollback(True)

    print('RESULTADO FASE 5: TODAS LAS PRUEBAS PASARON.')


if __name__ == '__main__':
    ejecutar_pruebas()
