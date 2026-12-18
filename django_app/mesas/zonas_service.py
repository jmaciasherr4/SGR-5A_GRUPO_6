"""
Utilidades para administrar las zonas de mesas reutilizando `mesa.zona`
y persistiendo zonas vacías de forma auxiliar en la tabla existente `configuracion`
(sin modificar la estructura de PostgreSQL).
"""

import json

from django.db import transaction
from django.utils import timezone

from nucleo.configuracion import invalidar_cache_config
from nucleo.models import Configuracion, Mesa

CLAVE_CATALOGO_ZONAS = 'zonas_mesas_catalogo'


def normalizar_nombre_zona(nombre: str) -> str:
    """Colapsa espacios múltiples y recorta extremos conservando tildes y espacios internos."""
    return ' '.join((nombre or '').split())


def clave_zona(nombre: str) -> str:
    """Clave insensible a mayúsculas/minúsculas y espacios extra para evitar duplicados."""
    return normalizar_nombre_zona(nombre).casefold()


def obtener_catalogo_zonas() -> list[str]:
    """Lee el catálogo auxiliar de zonas guardado en `configuracion`."""
    fila = Configuracion.objects.filter(clave=CLAVE_CATALOGO_ZONAS).first()
    if fila is None or not (fila.valor or '').strip():
        return []
    try:
        datos = json.loads(fila.valor)
    except (ValueError, TypeError):
        return []
    if not isinstance(datos, list):
        return []

    limpias: list[str] = []
    vistas: set[str] = set()
    for item in datos:
        if not isinstance(item, str):
            continue
        norm = normalizar_nombre_zona(item)
        if not norm or len(norm) > 50:
            continue
        k = norm.casefold()
        if k not in vistas:
            vistas.add(k)
            limpias.append(norm)
    return limpias


def guardar_catalogo_zonas(zonas: list[str], usuario_id: int | None = None) -> None:
    """Persiste el catálogo auxiliar de zonas en `configuracion`."""
    limpias: list[str] = []
    vistas: set[str] = set()
    for item in zonas:
        norm = normalizar_nombre_zona(item)
        if not norm or len(norm) > 50:
            continue
        k = norm.casefold()
        if k not in vistas:
            vistas.add(k)
            limpias.append(norm)
    limpias.sort(key=lambda z: z.casefold())

    Configuracion.objects.update_or_create(
        clave=CLAVE_CATALOGO_ZONAS,
        defaults={
            'valor': json.dumps(limpias, ensure_ascii=False),
            'tipo': 'texto_largo',
            'grupo': 'parametros',
            'etiqueta': 'Catálogo auxiliar de zonas de mesas',
            'orden': 99,
            'actualizado_en': timezone.now(),
            'actualizado_por_id': usuario_id,
        },
    )
    invalidar_cache_config()


def listar_zonas_con_mesas(filtro_q: str = '') -> tuple[list[dict], dict[str, int]]:
    """
    Construye el listado completo de zonas (desde `mesa.zona` + catálogo vacío),
    incluyendo cantidad de mesas, capacidad total y detalle de cada mesa asociada.
    """
    mesas = list(Mesa.objects.order_by('numero'))
    catalogo = obtener_catalogo_zonas()

    mapa: dict[str, dict] = {}
    clave_a_real: dict[str, str] = {}

    for z in catalogo:
        k = clave_zona(z)
        if k and k not in mapa:
            clave_a_real[k] = z
            mapa[k] = {
                'zona': z,
                'total_mesas': 0,
                'capacidad_total': 0,
                'mesas': [],
                'en_catalogo': True,
            }

    for m in mesas:
        nombre_real = m.zona
        k = clave_zona(nombre_real)
        if not k:
            continue
        if k not in mapa:
            clave_a_real[k] = nombre_real
            mapa[k] = {
                'zona': nombre_real,
                'total_mesas': 0,
                'capacidad_total': 0,
                'mesas': [],
                'en_catalogo': False,
            }
        else:
            # Si hay mesas con ese nombre en BD, priorizar el nombre real almacenado en mesa.zona
            if mapa[k]['total_mesas'] == 0:
                mapa[k]['zona'] = nombre_real
                clave_a_real[k] = nombre_real

        entrada = mapa[k]
        entrada['total_mesas'] += 1
        entrada['capacidad_total'] += int(m.capacidad or 0)
        entrada['mesas'].append({
            'id': m.id,
            'numero': m.numero,
            'capacidad': m.capacidad,
            'estado': m.estado,
        })

    todas = sorted(mapa.values(), key=lambda x: x['zona'].casefold())
    resumen = {
        'total_zonas': len(todas),
        'con_mesas': sum(1 for z in todas if z['total_mesas'] > 0),
        'vacias': sum(1 for z in todas if z['total_mesas'] == 0),
    }

    q_norm = normalizar_nombre_zona(filtro_q).casefold()
    if q_norm:
        filtradas = []
        for z in todas:
            coincide_zona = q_norm in z['zona'].casefold()
            coincide_mesa = any(
                q_norm in str(m['numero']) or q_norm in f"{m['numero']:02d}"
                for m in z['mesas']
            )
            if coincide_zona or coincide_mesa:
                filtradas.append(z)
        return filtradas, resumen

    return todas, resumen


def resolver_zona_existente(nombre_buscado: str) -> tuple[str | None, list[str]]:
    """
    Busca una zona existente por comparación normalizada (case-insensitive) en `mesa.zona`
    y en el catálogo auxiliar. Retorna (nombre_exacto_en_bd_o_catalogo, variantes_en_mesa).
    """
    objetivo_k = clave_zona(nombre_buscado)
    if not objetivo_k:
        return None, []

    variantes_mesa = [
        z for z in Mesa.objects.values_list('zona', flat=True).distinct()
        if clave_zona(z) == objetivo_k
    ]
    if variantes_mesa:
        exacta = next((z for z in variantes_mesa if z == nombre_buscado), variantes_mesa[0])
        return exacta, variantes_mesa

    for z in obtener_catalogo_zonas():
        if clave_zona(z) == objetivo_k:
            return z, []

    return None, []


def obtener_nombres_zonas_disponibles() -> list[str]:
    """Devuelve todos los nombres de zonas reales y de catálogo para sugerencias."""
    zonas, _ = listar_zonas_con_mesas()
    nombres = [z['zona'] for z in zonas]
    if not nombres:
        return ['Salón Principal', 'Terraza']
    return nombres


def crear_zona_en_catalogo(nombre_nuevo: str, usuario_id: int | None = None) -> tuple[bool, str]:
    """Crea una nueva zona en el catálogo verificando que no exista duplicada."""
    limpio = normalizar_nombre_zona(nombre_nuevo)
    if not limpio:
        return False, 'El nombre de la zona es obligatorio.'
    if len(limpio) > 50:
        return False, 'El nombre de la zona no puede superar los 50 caracteres.'

    with transaction.atomic():
        existente, _ = resolver_zona_existente(limpio)
        if existente is not None:
            return False, f'Ya existe una zona registrada como "{existente}".'

        catalogo = obtener_catalogo_zonas()
        catalogo.append(limpio)
        guardar_catalogo_zonas(catalogo, usuario_id=usuario_id)

    return True, f'Zona "{limpio}" creada correctamente.'


def renombrar_zona_seguro(
    zona_actual: str,
    zona_nueva: str,
    usuario_id: int | None = None,
) -> tuple[bool, str]:
    """Renombra una zona actualizando todas sus mesas y el catálogo en una transacción."""
    nuevo_limpio = normalizar_nombre_zona(zona_nueva)
    if not nuevo_limpio:
        return False, 'El nuevo nombre de la zona es obligatorio.'
    if len(nuevo_limpio) > 50:
        return False, 'El nombre de la zona no puede superar los 50 caracteres.'

    with transaction.atomic():
        nombre_actual, variantes = resolver_zona_existente(zona_actual)
        if nombre_actual is None:
            return False, f'No se encontró la zona "{zona_actual}".'

        if nombre_actual == nuevo_limpio and len(variantes) <= 1:
            return True, f'La zona "{nombre_actual}" ya tiene ese nombre.'

        conflicto, _ = resolver_zona_existente(nuevo_limpio)
        if conflicto is not None and clave_zona(conflicto) != clave_zona(nombre_actual):
            return False, f'No se puede renombrar a "{nuevo_limpio}" porque ya existe la zona "{conflicto}".'

        actualizadas = 0
        if variantes:
            actualizadas = Mesa.objects.filter(zona__in=variantes).update(zona=nuevo_limpio)

        catalogo = obtener_catalogo_zonas()
        k_actual = clave_zona(nombre_actual)
        estaba_en_catalogo = any(clave_zona(z) == k_actual for z in catalogo)
        if estaba_en_catalogo or actualizadas == 0:
            nuevo_catalogo = [z for z in catalogo if clave_zona(z) != k_actual]
            nuevo_catalogo.append(nuevo_limpio)
            guardar_catalogo_zonas(nuevo_catalogo, usuario_id=usuario_id)

    if actualizadas > 0:
        return True, f'Zona "{nombre_actual}" renombrada a "{nuevo_limpio}" en {actualizadas} mesa(s).'
    return True, f'Zona vacía "{nombre_actual}" renombrada a "{nuevo_limpio}".'


def eliminar_zona_seguro(
    zona_eliminar: str,
    zona_destino: str = '',
    usuario_id: int | None = None,
) -> tuple[bool, str]:
    """
    Elimina una zona vacía de forma directa, o reasigna transaccionalmente sus mesas
    a `zona_destino` antes de eliminarla. Si tiene mesas y no hay destino válido, bloquea.
    """
    destino_raw = normalizar_nombre_zona(zona_destino)

    with transaction.atomic():
        nombre_actual, variantes = resolver_zona_existente(zona_eliminar)
        if nombre_actual is None:
            return False, f'La zona "{zona_eliminar}" no existe.'

        mesas_afectadas = Mesa.objects.filter(zona__in=variantes) if variantes else Mesa.objects.none()
        total_mesas = mesas_afectadas.count()

        if total_mesas > 0 and not destino_raw:
            return (
                False,
                f'No se puede eliminar la zona "{nombre_actual}" porque tiene {total_mesas} mesa(s) asociada(s). '
                'Selecciona una zona destino para reasignarlas antes de eliminar o reubícalas desde Mesas.',
            )

        reasignadas = 0
        destino_canonico = ''
        if total_mesas > 0:
            destino_canonico, _ = resolver_zona_existente(destino_raw)
            if destino_canonico is None:
                return False, f'La zona destino "{destino_raw}" no existe.'
            if clave_zona(destino_canonico) == clave_zona(nombre_actual):
                return False, 'La zona destino debe ser diferente a la zona que deseas eliminar.'
            reasignadas = mesas_afectadas.update(zona=destino_canonico)

        catalogo = obtener_catalogo_zonas()
        k_eliminar = clave_zona(nombre_actual)
        nuevo_catalogo = [z for z in catalogo if clave_zona(z) != k_eliminar]
        if nuevo_catalogo != catalogo:
            guardar_catalogo_zonas(nuevo_catalogo, usuario_id=usuario_id)

    if reasignadas > 0:
        return (
            True,
            f'Se reasignaron {reasignadas} mesa(s) a "{destino_canonico}" y se eliminó la zona "{nombre_actual}".',
        )
    return True, f'Zona "{nombre_actual}" eliminada correctamente.'
