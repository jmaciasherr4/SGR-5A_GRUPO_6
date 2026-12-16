"""
Vistas del módulo Usuarios y roles (Pantalla 12, solo administrador):
- Listado con tarjetas resumen, filtro por rol y búsqueda
- Alta y edición (persona + usuario) con bcrypt (10 rondas)
- Restablecimiento de contraseña (mínimo 8 caracteres)
- Baja lógica (activar/desactivar) y eliminación segura respetando ON DELETE RESTRICT
"""

import logging

import bcrypt
from django.contrib import messages
from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from nucleo.auth import ETIQUETAS_ROL
from nucleo.db import extraer_mensaje_bd
from nucleo.decoradores import roles_permitidos
from nucleo.models import Cliente, Persona, Rol, Usuario
from usuarios.forms import RestablecerClaveForm, UsuarioCrearForm, UsuarioEditarForm

logger = logging.getLogger(__name__)

# Mapa de permisos resumidos para mostrar en vista previa del formulario (04_nuevo_usuario.png)
PERMISOS_POR_ROL_RESUMEN: dict[str, list[tuple[str, bool]]] = {
    'administrador': [
        ('Usuarios y roles', True),
        ('Clientes, Mesas y Menú (CRUD)', True),
        ('Pedidos, Cocina y Facturación', True),
        ('Configuración del sitio y parámetros', True),
        ('Reportes e Inventario', True),
    ],
    'mesero': [
        ('Clientes y Reservas', True),
        ('Mesas (ver y cambiar estado)', True),
        ('Menú (solo consulta)', True),
        ('Pedidos (crear, editar pendiente, entregar)', True),
        ('Usuarios / Cocina / Facturación / Configuración', False),
    ],
    'cajero': [
        ('Facturación y comprobantes', True),
        ('Pedidos entregados pendientes de cobro', True),
        ('Usuarios / Mesas / Cocina / Configuración', False),
    ],
    'cocinero': [
        ('Pantalla de Cocina en tiempo real', True),
        ('Menú (solo consulta)', True),
        ('Usuarios / Mesas / Pedidos / Facturación', False),
    ],
}


def _hash_bcrypt_10(password_plano: str) -> str:
    return bcrypt.hashpw(password_plano.encode('utf-8'), bcrypt.gensalt(rounds=10)).decode('utf-8')


def _iniciales(nombres: str, apellidos: str, username: str) -> str:
    n = (nombres or '').strip()
    a = (apellidos or '').strip()
    if n and a:
        return (n[0] + a[0]).upper()
    if n:
        return n[:2].upper()
    return (username or 'US')[:2].upper()


@roles_permitidos('administrador')
def index(request: HttpRequest) -> HttpResponse:
    """Listado general de usuarios con resumen, filtros por rol y búsqueda."""
    busqueda = (request.GET.get('q') or '').strip()
    rol_filtro = (request.GET.get('rol') or '').strip().lower()

    roles = list(Rol.objects.all().order_by('id'))
    nombres_roles = {r.nombre.lower() for r in roles}
    if rol_filtro not in nombres_roles:
        rol_filtro = ''

    todos_qs = Usuario.objects.select_related('persona', 'rol').order_by('id')
    total_usuarios = todos_qs.count()
    total_activos = todos_qs.filter(activo=True).count()
    total_inactivos = total_usuarios - total_activos

    qs = todos_qs
    if rol_filtro:
        qs = qs.filter(rol__nombre=rol_filtro)
    if busqueda:
        qs = qs.filter(
            Q(username__icontains=busqueda)
            | Q(persona__nombres__icontains=busqueda)
            | Q(persona__apellidos__icontains=busqueda)
            | Q(persona__documento__icontains=busqueda)
        )

    usuarios_lista = []
    for u in qs:
        nombre_completo = f'{u.persona.nombres} {u.persona.apellidos}'.strip()
        usuarios_lista.append({
            'id': u.id,
            'username': u.username,
            'nombre_completo': nombre_completo,
            'iniciales': _iniciales(u.persona.nombres, u.persona.apellidos, u.username),
            'documento': u.persona.documento,
            'telefono': u.persona.telefono or '—',
            'rol_nombre': u.rol.nombre,
            'rol_etiqueta': ETIQUETAS_ROL.get(u.rol.nombre, u.rol.nombre.capitalize()),
            'activo': u.activo,
            'creado_en': u.creado_en,
            'es_actual': u.id == request.usuario['id'],
        })

    return render(
        request,
        'usuarios/index.html',
        {
            'usuarios': usuarios_lista,
            'roles': roles,
            'rol_filtro': rol_filtro,
            'busqueda': busqueda,
            'resumen': {
                'total': total_usuarios,
                'activos': total_activos,
                'inactivos': total_inactivos,
                'roles': len(roles),
            },
        },
    )


@roles_permitidos('administrador')
def crear(request: HttpRequest) -> HttpResponse:
    """Crea una nueva cuenta de usuario junto con su registro en persona."""
    if request.method == 'POST':
        form = UsuarioCrearForm(request.POST)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                with transaction.atomic():
                    persona = Persona.objects.create(
                        nombres=datos['nombres'],
                        apellidos=datos['apellidos'],
                        documento=datos['documento'],
                        telefono=datos['telefono'] or None,
                    )
                    Usuario.objects.create(
                        persona=persona,
                        username=datos['username'],
                        password_hash=_hash_bcrypt_10(datos['password']),
                        rol_id=datos['rol_id'],
                        activo=bool(datos['activo']),
                        creado_en=timezone.now(),
                    )
                messages.success(
                    request,
                    f"Usuario @{datos['username']} creado correctamente.",
                )
                return redirect('usuarios_lista')
            except IntegrityError:
                messages.error(
                    request,
                    'No se pudo crear el usuario porque el documento o nombre de usuario ya existe.',
                )
            except DatabaseError as exc:
                messages.error(request, extraer_mensaje_bd(exc))
    else:
        form = UsuarioCrearForm(initial={'activo': True})

    roles = list(Rol.objects.all().order_by('id'))
    return render(
        request,
        'usuarios/formulario.html',
        {
            'modo': 'crear',
            'form': form,
            'roles': roles,
            'permisos_mapa': PERMISOS_POR_ROL_RESUMEN,
        },
    )


@roles_permitidos('administrador')
def editar(request: HttpRequest, usuario_id: int) -> HttpResponse:
    """Edita datos personales, usuario, rol y estado activo; incluye formulario de clave."""
    usuario_obj = get_object_or_404(Usuario.objects.select_related('persona', 'rol'), id=usuario_id)
    persona_obj = usuario_obj.persona
    es_actual = usuario_obj.id == request.usuario['id']

    if request.method == 'POST':
        form = UsuarioEditarForm(
            request.POST,
            persona_id=persona_obj.id,
            usuario_id=usuario_obj.id,
        )
        if form.is_valid():
            datos = form.cleaned_data
            nuevo_activo = bool(datos['activo'])
            if es_actual and not nuevo_activo:
                messages.error(request, 'No puedes desactivar tu propia cuenta mientras estás conectado.')
            else:
                try:
                    with transaction.atomic():
                        persona_obj.nombres = datos['nombres']
                        persona_obj.apellidos = datos['apellidos']
                        persona_obj.documento = datos['documento']
                        persona_obj.telefono = datos['telefono'] or None
                        persona_obj.save(update_fields=['nombres', 'apellidos', 'documento', 'telefono'])

                        usuario_obj.username = datos['username']
                        usuario_obj.rol_id = datos['rol_id']
                        usuario_obj.activo = nuevo_activo
                        usuario_obj.save(update_fields=['username', 'rol_id', 'activo'])

                    messages.success(request, f'Usuario @{usuario_obj.username} actualizado correctamente.')
                    return redirect('usuarios_lista')
                except IntegrityError:
                    messages.error(
                        request,
                        'Ya existe otro registro con el mismo documento o nombre de usuario.',
                    )
                except DatabaseError as exc:
                    messages.error(request, extraer_mensaje_bd(exc))
    else:
        form = UsuarioEditarForm(
            initial={
                'nombres': persona_obj.nombres,
                'apellidos': persona_obj.apellidos,
                'documento': persona_obj.documento,
                'telefono': persona_obj.telefono or '',
                'username': usuario_obj.username,
                'rol_id': str(usuario_obj.rol_id),
                'activo': usuario_obj.activo,
            },
            persona_id=persona_obj.id,
            usuario_id=usuario_obj.id,
        )

    roles = list(Rol.objects.all().order_by('id'))
    return render(
        request,
        'usuarios/formulario.html',
        {
            'modo': 'editar',
            'usuario_obj': usuario_obj,
            'es_actual': es_actual,
            'form': form,
            'clave_form': RestablecerClaveForm(),
            'roles': roles,
            'permisos_mapa': PERMISOS_POR_ROL_RESUMEN,
        },
    )


@require_POST
@roles_permitidos('administrador')
def restablecer_clave(request: HttpRequest, usuario_id: int) -> HttpResponse:
    """Restablece la contraseña de un usuario usando bcrypt de 10 rondas."""
    usuario_obj = get_object_or_404(Usuario.objects.select_related('persona', 'rol'), id=usuario_id)
    clave_form = RestablecerClaveForm(request.POST)
    if clave_form.is_valid():
        nueva = clave_form.cleaned_data['password']
        try:
            with transaction.atomic():
                usuario_obj.password_hash = _hash_bcrypt_10(nueva)
                usuario_obj.save(update_fields=['password_hash'])
            messages.success(
                request,
                f'Contraseña de @{usuario_obj.username} actualizada correctamente.',
            )
            return redirect('usuarios_editar', usuario_id=usuario_obj.id)
        except DatabaseError as exc:
            messages.error(request, extraer_mensaje_bd(exc))
    else:
        for errs in clave_form.errors.values():
            for err in errs:
                messages.error(request, err)

    return redirect('usuarios_editar', usuario_id=usuario_obj.id)


@require_POST
@roles_permitidos('administrador')
def toggle_activo(request: HttpRequest, usuario_id: int) -> HttpResponse:
    """Activa o desactiva un usuario (baja lógica que conserva historial)."""
    usuario_obj = get_object_or_404(Usuario, id=usuario_id)
    if usuario_obj.id == request.usuario['id']:
        messages.error(request, 'No puedes desactivar tu propia cuenta en sesión.')
        return redirect('usuarios_lista')

    try:
        with transaction.atomic():
            usuario_obj.activo = not usuario_obj.activo
            usuario_obj.save(update_fields=['activo'])
        estado_txt = 'activado' if usuario_obj.activo else 'desactivado'
        messages.success(request, f'Usuario @{usuario_obj.username} {estado_txt} correctamente.')
    except DatabaseError as exc:
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('usuarios_lista')


@require_POST
@roles_permitidos('administrador')
def eliminar(request: HttpRequest, usuario_id: int) -> HttpResponse:
    """
    Elimina un usuario únicamente si no tiene historial ni registros relacionados
    (ON DELETE RESTRICT). Si existe restricción FK, informa y recomienda desactivar.
    """
    usuario_obj = get_object_or_404(Usuario.objects.select_related('persona'), id=usuario_id)
    if usuario_obj.id == request.usuario['id']:
        messages.error(request, 'No puedes eliminar tu propia cuenta mientras estás conectado.')
        return redirect('usuarios_lista')

    username = usuario_obj.username
    persona_obj = usuario_obj.persona

    try:
        with transaction.atomic():
            usuario_obj.delete()
            if not Cliente.objects.filter(persona_id=persona_obj.id).exists() and not Usuario.objects.filter(persona_id=persona_obj.id).exists():
                persona_obj.delete()
        messages.success(request, f'Usuario @{username} eliminado permanentemente.')
    except IntegrityError:
        messages.warning(
            request,
            f'No se puede eliminar a @{username} porque conserva historial de pedidos, facturas, movimientos o configuración en PostgreSQL. Puedes desactivarlo para conservar la integridad.',
        )
    except DatabaseError as exc:
        logger.error('Error al eliminar usuario %s: %s', usuario_id, type(exc).__name__)
        messages.error(request, extraer_mensaje_bd(exc))

    return redirect('usuarios_lista')
