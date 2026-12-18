"""
Vistas del módulo Clientes (RF-04):
- Lista con búsqueda y categoría calculada con fn_clasificar_cliente
- Registro usando CALL sp_registrar_cliente
- Edición y eliminación respetando ON DELETE RESTRICT
"""

import logging

from django.contrib import messages
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from clientes.forms import ClienteForm
from nucleo.db import SP_REGISTRAR_CLIENTE, extraer_mensaje_bd, llamar_procedimiento
from nucleo.decoradores import roles_permitidos
from nucleo.models import Cliente, Persona

logger = logging.getLogger(__name__)


def _iniciales(nombres: str, apellidos: str) -> str:
    n = (nombres or '').strip()
    a = (apellidos or '').strip()
    if n and a:
        return (n[0] + a[0]).upper()
    return (n[:2] or 'CL').upper()


def _listar_clientes_con_categoria(busqueda: str) -> tuple[list[dict], int]:
    """Consulta parametrizada de clientes incluyendo fn_clasificar_cliente."""
    termino = (busqueda or '').strip()
    with connection.cursor() as cursor:
        cursor.execute('SELECT COUNT(*) FROM cliente;')
        total_general = int(cursor.fetchone()[0])

        sql = """
            SELECT
                c.id,
                p.nombres,
                p.apellidos,
                p.documento,
                p.telefono,
                p.correo,
                c.creado_en,
                fn_clasificar_cliente(c.id) AS categoria
            FROM cliente c
            INNER JOIN persona p ON p.id = c.persona_id
        """
        params = []
        if termino:
            sql += """
                WHERE p.nombres ILIKE %s
                   OR p.apellidos ILIKE %s
                   OR (p.nombres || ' ' || p.apellidos) ILIKE %s
                   OR p.documento ILIKE %s
                   OR COALESCE(p.correo, '') ILIKE %s
            """
            patron = f'%{termino}%'
            params.extend([patron, patron, patron, patron, patron])

        sql += ' ORDER BY c.id DESC;'
        cursor.execute(sql, params)
        filas = cursor.fetchall()

    clientes = [
        {
            'id': fila[0],
            'nombres': fila[1],
            'apellidos': fila[2],
            'nombre_completo': f'{fila[1]} {fila[2]}'.strip(),
            'iniciales': _iniciales(fila[1], fila[2]),
            'documento': fila[3],
            'telefono': fila[4] or '—',
            'correo': fila[5] or '',
            'creado_en': fila[6],
            'categoria': (fila[7] or 'nuevo').lower(),
        }
        for fila in filas
    ]
    return clientes, total_general


@roles_permitidos('administrador', 'mesero')
def index(request: HttpRequest) -> HttpResponse:
    """Listado con búsqueda de clientes y panel lateral para nuevo registro."""
    from django.core.paginator import Paginator

    busqueda = (request.GET.get('q') or '').strip()

    if request.method == 'POST':
        form = ClienteForm(request.POST)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                with transaction.atomic():
                    cliente_id = llamar_procedimiento(
                        SP_REGISTRAR_CLIENTE,
                        [
                            datos['nombres'],
                            datos['apellidos'],
                            datos['documento'],
                            datos['telefono'] or None,
                            None,
                        ],
                        con_retorno=True,
                    )
                    if datos['correo'] and cliente_id:
                        cli_creado = Cliente.objects.select_related('persona').get(id=cliente_id)
                        Persona.objects.filter(id=cli_creado.persona_id).update(correo=datos['correo'])
                messages.success(
                    request,
                    f"Cliente {datos['nombres']} {datos['apellidos']} registrado correctamente (ID #{cliente_id}).",
                )
                return redirect('clientes_lista')
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))
    else:
        form = ClienteForm()

    clientes, total_general = _listar_clientes_con_categoria(busqueda)
    paginador = Paginator(clientes, 20)
    pagina = paginador.get_page(request.GET.get('page'))
    return render(
        request,
        'clientes/index.html',
        {
            'clientes': list(pagina.object_list),
            'page_obj': pagina,
            'total_filtrados': len(clientes),
            'total_general': total_general,
            'busqueda': busqueda,
            'form': form,
        },
    )


@roles_permitidos('administrador', 'mesero')
def editar(request: HttpRequest, cliente_id: int) -> HttpResponse:
    """Edita los datos personales de un cliente existente."""
    cliente = get_object_or_404(Cliente.objects.select_related('persona'), id=cliente_id)
    persona = cliente.persona

    if request.method == 'POST':
        form = ClienteForm(request.POST, persona_id=persona.id)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                with transaction.atomic():
                    persona.nombres = datos['nombres']
                    persona.apellidos = datos['apellidos']
                    persona.documento = datos['documento']
                    persona.telefono = datos['telefono'] or None
                    persona.correo = datos['correo'] or None
                    persona.save(update_fields=['nombres', 'apellidos', 'documento', 'telefono', 'correo'])
                messages.success(request, f'Cliente {persona.nombres} {persona.apellidos} actualizado.')
                return redirect('clientes_lista')
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))
    else:
        form = ClienteForm(
            initial={
                'nombres': persona.nombres,
                'apellidos': persona.apellidos,
                'documento': persona.documento,
                'telefono': persona.telefono or '',
                'correo': persona.correo or '',
            },
            persona_id=persona.id,
        )

    return render(
        request,
        'clientes/editar.html',
        {
            'cliente': cliente,
            'persona': persona,
            'form': form,
        },
    )


@require_POST
@roles_permitidos('administrador', 'mesero')
def eliminar(request: HttpRequest, cliente_id: int) -> HttpResponse:
    """Elimina un cliente solo si no tiene reservas ni datos relacionados (RESTRICT)."""
    cliente = get_object_or_404(Cliente.objects.select_related('persona'), id=cliente_id)
    persona = cliente.persona
    nombre = f'{persona.nombres} {persona.apellidos}'.strip()

    try:
        with transaction.atomic():
            cliente.delete()
            # Intentar eliminar persona solo si no está vinculada a un usuario
            if not persona.usuario_set.exists():
                persona.delete()
        messages.success(request, f'Cliente {nombre} eliminado correctamente.')
    except IntegrityError:
        messages.warning(
            request,
            f'No se puede eliminar a {nombre} porque tiene reservas u otros registros asociados en la base de datos.',
        )
    except DatabaseError as exc:
        logger.error('Error al eliminar cliente %s: %s', cliente_id, type(exc).__name__)
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('clientes_lista')
