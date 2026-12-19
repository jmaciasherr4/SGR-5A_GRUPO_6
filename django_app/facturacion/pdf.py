"""
Generador en memoria de comprobantes de factura en formato PDF (PDF 1.4).
Reproduce los datos y la estructura de la vista imprimible `templates/facturacion/detalle.html`
sin requerir dependencias externas adicionales (usa únicamente librería estándar y Pillow).
"""

import io
import logging
import zlib
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from PIL import Image

logger = logging.getLogger(__name__)

# Dimensiones A4 en puntos (72 pt = 1 pulgada)
_ANCHO_PAGINA = 595.28
_ALTO_PAGINA = 841.89
_MARGEN_X = 42.0
_MARGEN_SUP = 44.0
_MARGEN_INF = 48.0
_ANCHO_UTIL = _ANCHO_PAGINA - (_MARGEN_X * 2)  # 511.28 pt

# Ancho aproximado promedio en milésimas de em para Helvetica / Helvetica-Bold
_ANCHO_CHAR_HELVETICA: dict[str, int] = {
    ' ': 278, '!': 278, '"': 355, '#': 556, '$': 556, '%': 889, '&': 667, "'": 191,
    '(': 333, ')': 333, '*': 389, '+': 584, ',': 278, '-': 333, '.': 278, '/': 278,
    '0': 556, '1': 556, '2': 556, '3': 556, '4': 556, '5': 556, '6': 556, '7': 556,
    '8': 556, '9': 556, ':': 278, ';': 278, '<': 584, '=': 584, '>': 584, '?': 556,
    '@': 1015, 'A': 667, 'B': 667, 'C': 722, 'D': 722, 'E': 667, 'F': 611, 'G': 778,
    'H': 722, 'I': 278, 'J': 500, 'K': 667, 'L': 556, 'M': 833, 'N': 722, 'O': 778,
    'P': 667, 'Q': 778, 'R': 722, 'S': 667, 'T': 611, 'U': 722, 'V': 667, 'W': 944,
    'X': 667, 'Y': 667, 'Z': 611, '[': 278, '\\': 278, ']': 278, '^': 469, '_': 556,
    '`': 333, 'a': 556, 'b': 556, 'c': 500, 'd': 556, 'e': 556, 'f': 278, 'g': 556,
    'h': 556, 'i': 222, 'j': 222, 'k': 500, 'l': 222, 'm': 833, 'n': 556, 'o': 556,
    'p': 556, 'q': 556, 'r': 333, 's': 500, 't': 278, 'u': 556, 'v': 500, 'w': 722,
    'x': 500, 'y': 500, 'z': 500, 'á': 556, 'é': 556, 'í': 278, 'ó': 556, 'ú': 556,
    'ü': 556, 'ñ': 556, 'Á': 667, 'É': 667, 'Í': 278, 'Ó': 778, 'Ú': 722, 'Ü': 722,
    'Ñ': 722, '·': 278, '—': 1000, '¿': 611, '¡': 333,
}


def nombre_archivo_factura_pdf(factura) -> str:
    """Devuelve un nombre de archivo limpio y descriptivo para el PDF adjunto."""
    return f'Factura_{int(factura.id):06d}.pdf'


def _pdf_literal(texto: str) -> str:
    """Codifica texto en WinAnsi (cp1252) y escapa caracteres especiales PDF."""
    normalizado = str(texto or '').replace('\r', ' ').replace('\n', ' ')
    crudo = normalizado.encode('cp1252', errors='replace')
    escapado = bytearray()
    for byte in crudo:
        if byte in (40, 41, 92):  # '(', ')', '\'
            escapado.append(92)
        escapado.append(byte)
    return '(' + escapado.decode('latin-1') + ')'


def _medir_texto(texto: str, fuente: str, tamano: float) -> float:
    """Calcula el ancho aproximado de una cadena en puntos."""
    if fuente in ('F3', 'F4'):
        return len(texto) * 0.600 * tamano
    factor = 1.04 if fuente == 'F2' else 1.0
    total = 0.0
    for ch in str(texto or ''):
        total += _ANCHO_CHAR_HELVETICA.get(ch, 556)
    return (total / 1000.0) * tamano * factor


def _envolver_texto(texto: str, fuente: str, tamano: float, ancho_max: float) -> list[str]:
    """Divide un texto en líneas que quepan dentro de `ancho_max` puntos."""
    limpio = ' '.join(str(texto or '').split())
    if not limpio:
        return ['']
    palabras = limpio.split(' ')
    lineas: list[str] = []
    actual = ''
    for palabra in palabras:
        candidato = f'{actual} {palabra}'.strip()
        if _medir_texto(candidato, fuente, tamano) <= ancho_max:
            actual = candidato
            continue
        if actual:
            lineas.append(actual)
            actual = ''
        # Si una sola palabra supera ancho_max, se corta por caracteres
        if _medir_texto(palabra, fuente, tamano) <= ancho_max:
            actual = palabra
        else:
            trozo = ''
            for ch in palabra:
                if _medir_texto(trozo + ch, fuente, tamano) <= ancho_max or not trozo:
                    trozo += ch
                else:
                    lineas.append(trozo)
                    trozo = ch
            actual = trozo
    if actual:
        lineas.append(actual)
    return lineas or ['']


def _hex_a_rgb(valor_hex: str, defecto: tuple[float, float, float]) -> tuple[float, float, float]:
    limpio = (valor_hex or '').strip().lstrip('#')
    if len(limpio) != 6:
        return defecto
    try:
        r = int(limpio[0:2], 16) / 255.0
        g = int(limpio[2:4], 16) / 255.0
        b = int(limpio[4:6], 16) / 255.0
        return (r, g, b)
    except ValueError:
        return defecto


def _resolver_ruta_logo(config: dict) -> Path | None:
    """Busca el logo configurado (MEDIA_ROOT) o el logo por defecto en static/img/."""
    logo_rel = (config.get('logo') or '').strip().replace('\\', '/').lstrip('/')
    if logo_rel and '..' not in logo_rel:
        try:
            raiz_media = Path(settings.MEDIA_ROOT).resolve()
            candidato = (raiz_media / logo_rel).resolve()
            candidato.relative_to(raiz_media)
            if candidato.is_file():
                return candidato
        except (OSError, ValueError):
            pass

    por_defecto = Path(settings.BASE_DIR) / 'static' / 'img' / 'logo_SGR.png'
    if por_defecto.is_file():
        return por_defecto
    return None


def _cargar_logo_pdf_bytes(config: dict) -> tuple[int, int, bytes] | None:
    """Convierte el logo a RGB comprimido con zlib para embeberlo como XObject /Image."""
    ruta = _resolver_ruta_logo(config)
    if ruta is None:
        return None
    try:
        with Image.open(ruta) as img:
            if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
                rgba = img.convert('RGBA')
                fondo = Image.new('RGB', rgba.size, (255, 255, 255))
                fondo.paste(rgba, mask=rgba.split()[3])
                rgb = fondo
            else:
                rgb = img.convert('RGB')
            rgb.thumbnail((180, 180), Image.Resampling.LANCZOS)
            ancho, alto = rgb.size
            datos_comprimidos = zlib.compress(rgb.tobytes(), level=6)
            return ancho, alto, datos_comprimidos
    except Exception as exc:
        logger.warning('No se pudo cargar logo para PDF de factura: %s', exc)
        return None


class _ConstructorPaginasPDF:
    """Acumula comandos gráficos por página y ensambla el archivo PDF 1.4 válido."""

    def __init__(self, logo_rgb: tuple[int, int, bytes] | None = None):
        self.paginas: list[list[str]] = [[]]
        self.logo_rgb = logo_rgb
        self.y = _ALTO_PAGINA - _MARGEN_SUP

    @property
    def cmds(self) -> list[str]:
        return self.paginas[-1]

    def nueva_pagina(self) -> None:
        self.paginas.append([])
        self.y = _ALTO_PAGINA - _MARGEN_SUP

    def asegurar_espacio(self, alto_necesario: float) -> bool:
        """Crea nueva página si no hay espacio suficiente. Retorna True si saltó."""
        if self.y - alto_necesario < _MARGEN_INF:
            self.nueva_pagina()
            return True
        return False

    def texto(
        self,
        x: float,
        y: float,
        contenido: str,
        fuente: str = 'F1',
        tamano: float = 10.0,
        color: tuple[float, float, float] = (0.12, 0.13, 0.18),
        alinear: str = 'left',
    ) -> None:
        px = x
        if alinear == 'right':
            px = x - _medir_texto(contenido, fuente, tamano)
        elif alinear == 'center':
            px = x - (_medir_texto(contenido, fuente, tamano) / 2.0)
        r, g, b = color
        self.cmds.append(
            f'BT /{fuente} {tamano:.2f} Tf {r:.3f} {g:.3f} {b:.3f} rg '
            f'1 0 0 1 {px:.2f} {y:.2f} Tm {_pdf_literal(contenido)} Tj ET'
        )

    def rectangulo(
        self,
        x: float,
        y_inferior: float,
        ancho: float,
        alto: float,
        relleno: tuple[float, float, float] | None = None,
        borde: tuple[float, float, float] | None = None,
        grosor: float = 0.75,
    ) -> None:
        partes = ['q']
        if relleno is not None:
            partes.append(f'{relleno[0]:.3f} {relleno[1]:.3f} {relleno[2]:.3f} rg')
        if borde is not None:
            partes.append(f'{borde[0]:.3f} {borde[1]:.3f} {borde[2]:.3f} RG {grosor:.2f} w')
        op = 'B' if (relleno and borde) else ('f' if relleno else 'S')
        partes.append(f'{x:.2f} {y_inferior:.2f} {ancho:.2f} {alto:.2f} re {op} Q')
        self.cmds.append(' '.join(partes))

    def linea(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        color: tuple[float, float, float] = (0.87, 0.89, 0.92),
        grosor: float = 0.75,
    ) -> None:
        r, g, b = color
        self.cmds.append(
            f'q {r:.3f} {g:.3f} {b:.3f} RG {grosor:.2f} w '
            f'{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q'
        )

    def imagen_logo(self, x: float, y_inferior: float, ancho: float, alto: float) -> None:
        if self.logo_rgb is None:
            return
        self.cmds.append(
            f'q {ancho:.2f} 0 0 {alto:.2f} {x:.2f} {y_inferior:.2f} cm /Im1 Do Q'
        )

    def compilar(self) -> bytes:
        objetos: list[bytes] = []

        def agregar_objeto(cuerpo: bytes) -> int:
            objetos.append(cuerpo)
            return len(objetos)

        # 1: Catalog (marcador), 2: Pages (marcador)
        agregar_objeto(b'')
        agregar_objeto(b'')

        # 3..6: Fuentes estándar con codificación WinAnsi (soporte completo de tildes y ñ)
        f1_id = agregar_objeto(
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>'
        )
        f2_id = agregar_objeto(
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>'
        )
        f3_id = agregar_objeto(
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>'
        )
        f4_id = agregar_objeto(
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>'
        )

        im1_id = None
        if self.logo_rgb is not None:
            w_img, h_img, img_z = self.logo_rgb
            cab_img = (
                f'<< /Type /XObject /Subtype /Image /Width {w_img} /Height {h_img} '
                f'/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode '
                f'/Length {len(img_z)} >>\nstream\n'
            ).encode('ascii')
            im1_id = agregar_objeto(cab_img + img_z + b'\nendstream')

        recursos = (
            f'<< /Font << /F1 {f1_id} 0 R /F2 {f2_id} 0 R /F3 {f3_id} 0 R /F4 {f4_id} 0 R >>'
        )
        if im1_id is not None:
            recursos += f' /XObject << /Im1 {im1_id} 0 R >>'
        recursos += ' >>'
        recursos_bytes = recursos.encode('ascii')

        page_ids: list[int] = []
        pages_obj_num = 2
        for cmds_pagina in self.paginas:
            stream_raw = '\n'.join(cmds_pagina).encode('latin-1')
            stream_z = zlib.compress(stream_raw, level=6)
            cont_cab = f'<< /Length {len(stream_z)} /Filter /FlateDecode >>\nstream\n'.encode('ascii')
            cont_id = agregar_objeto(cont_cab + stream_z + b'\nendstream')
            page_dict = (
                f'<< /Type /Page /Parent {pages_obj_num} 0 R '
                f'/MediaBox [0 0 {_ANCHO_PAGINA:.2f} {_ALTO_PAGINA:.2f}] '
                f'/Resources {recursos_bytes.decode("ascii")} '
                f'/Contents {cont_id} 0 R >>'
            ).encode('ascii')
            page_ids.append(agregar_objeto(page_dict))

        kids_str = ' '.join(f'{pid} 0 R' for pid in page_ids)
        objetos[0] = b'<< /Type /Catalog /Pages 2 0 R >>'
        objetos[1] = f'<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>'.encode('ascii')

        salida = io.BytesIO()
        salida.write(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
        offsets = [0]
        for idx, cuerpo in enumerate(objetos, start=1):
            offsets.append(salida.tell())
            salida.write(f'{idx} 0 obj\n'.encode('ascii'))
            salida.write(cuerpo)
            salida.write(b'\nendobj\n')

        xref_pos = salida.tell()
        salida.write(f'xref\n0 {len(objetos) + 1}\n'.encode('ascii'))
        salida.write(b'0000000000 65535 f \n')
        for off in offsets[1:]:
            salida.write(f'{off:010d} 00000 n \n'.encode('ascii'))
        salida.write(
            (
                f'trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\n'
                f'startxref\n{xref_pos}\n%%EOF\n'
            ).encode('ascii')
        )
        return salida.getvalue()


def generar_pdf_factura(factura, datos_factura: dict, config: dict) -> bytes:
    """
    Genera en memoria el archivo PDF de la factura reutilizando exactamente
    `factura`, `datos_factura` (desglose, detalles, pagos, emitida_local) y `config`.
    """
    color_primario = _hex_a_rgb(config.get('color_primario', '#5E4B8E'), (0.369, 0.294, 0.557))
    color_fondo = (0.965, 0.969, 0.984)     # #F6F7FB equivalente a --sgr-fondo
    color_borde = (0.867, 0.886, 0.918)     # borde Bootstrap suave
    color_texto = (0.125, 0.145, 0.180)
    color_gris = (0.424, 0.459, 0.490)
    color_exito = (0.098, 0.529, 0.329)

    logo_rgb = _cargar_logo_pdf_bytes(config)
    doc = _ConstructorPaginasPDF(logo_rgb=logo_rgb)

    nombre_sitio = config.get('nombre_restaurante', 'Sistema de Gestión de Restaurante')
    eslogan = config.get('eslogan', '')
    emitida_local = datos_factura['emitida_local']
    fecha_txt = emitida_local.strftime('%d/%m/%Y %H:%M')

    pedido = factura.pedido
    if pedido.tipo == 'mesa' and pedido.mesa:
        origen_txt = f'Mesa {pedido.mesa.numero:02d} ({pedido.mesa.zona})'
    else:
        origen_txt = 'Para llevar'
    cajero_txt = f'{factura.usuario.persona.nombres} {factura.usuario.persona.apellidos}'

    # --- 1. Cabecera del comprobante ---
    y_top = doc.y
    x_texto = _MARGEN_X
    if logo_rgb is not None:
        tam_logo = 44.0
        doc.rectangulo(
            _MARGEN_X,
            y_top - tam_logo,
            tam_logo,
            tam_logo,
            relleno=(1.0, 1.0, 1.0),
            borde=color_borde,
            grosor=0.6,
        )
        doc.imagen_logo(_MARGEN_X + 2.0, y_top - tam_logo + 2.0, tam_logo - 4.0, tam_logo - 4.0)
        x_texto = _MARGEN_X + tam_logo + 12.0

    lineas_sitio = _envolver_texto(nombre_sitio, 'F2', 13.5, 290.0)
    y_titulo = y_top - 14.0
    for idx_l, lin in enumerate(lineas_sitio[:2]):
        doc.texto(x_texto, y_titulo - (idx_l * 15.0), lin, fuente='F2', tamano=13.5, color=color_texto)
    if eslogan:
        y_eslogan = y_titulo - (min(len(lineas_sitio), 2) * 15.0) - 2.0
        for idx_e, lin_e in enumerate(_envolver_texto(eslogan, 'F1', 9.0, 290.0)[:2]):
            doc.texto(x_texto, y_eslogan - (idx_e * 11.0), lin_e, fuente='F1', tamano=9.0, color=color_gris)

    x_der = _MARGEN_X + _ANCHO_UTIL
    doc.texto(x_der, y_top - 14.0, f'Factura #{factura.id}', fuente='F2', tamano=12.0, color=color_primario, alinear='right')
    doc.texto(x_der, y_top - 29.0, f'{fecha_txt} (Guayaquil)', fuente='F1', tamano=9.0, color=color_gris, alinear='right')
    doc.texto(x_der, y_top - 42.0, f'Pedido #{factura.pedido_id}', fuente='F1', tamano=9.0, color=color_gris, alinear='right')

    doc.y = y_top - 58.0
    doc.linea(_MARGEN_X, doc.y, _MARGEN_X + _ANCHO_UTIL, doc.y, color=color_borde, grosor=0.9)
    doc.y -= 18.0

    # --- 2. Metadatos (Origen, Forma de pago, Cajero) ---
    doc.texto(_MARGEN_X, doc.y, 'Origen del pedido', fuente='F1', tamano=8.5, color=color_gris)
    doc.texto(_MARGEN_X + 210.0, doc.y, 'Forma de pago', fuente='F1', tamano=8.5, color=color_gris)
    doc.texto(_MARGEN_X + 335.0, doc.y, 'Cajero', fuente='F1', tamano=8.5, color=color_gris)
    doc.y -= 14.0

    origen_wrap = _envolver_texto(origen_txt, 'F2', 9.5, 195.0)
    cajero_wrap = _envolver_texto(cajero_txt, 'F2', 9.5, 170.0)
    doc.texto(_MARGEN_X, doc.y, origen_wrap[0], fuente='F2', tamano=9.5, color=color_texto)
    doc.texto(_MARGEN_X + 210.0, doc.y, factura.forma_pago.capitalize(), fuente='F2', tamano=9.5, color=color_exito)
    doc.texto(_MARGEN_X + 335.0, doc.y, cajero_wrap[0], fuente='F2', tamano=9.5, color=color_texto)
    if len(origen_wrap) > 1 or len(cajero_wrap) > 1:
        doc.y -= 12.0
        if len(origen_wrap) > 1:
            doc.texto(_MARGEN_X, doc.y, origen_wrap[1], fuente='F2', tamano=9.5, color=color_texto)
        if len(cajero_wrap) > 1:
            doc.texto(_MARGEN_X + 335.0, doc.y, cajero_wrap[1], fuente='F2', tamano=9.5, color=color_texto)

    doc.y -= 14.0
    doc.linea(_MARGEN_X, doc.y, _MARGEN_X + _ANCHO_UTIL, doc.y, color=color_borde, grosor=0.9)
    doc.y -= 18.0

    # --- 3. Tabla de platos ---
    col_plato_x = _MARGEN_X + 8.0
    col_cant_x = _MARGEN_X + 325.0
    col_punit_x = _MARGEN_X + 415.0
    col_sub_x = _MARGEN_X + _ANCHO_UTIL - 8.0

    def dibujar_cabecera_tabla() -> None:
        h_cab = 24.0
        doc.rectangulo(
            _MARGEN_X,
            doc.y - h_cab,
            _ANCHO_UTIL,
            h_cab,
            relleno=color_fondo,
            borde=color_borde,
            grosor=0.6,
        )
        y_txt = doc.y - 16.0
        doc.texto(col_plato_x, y_txt, 'PLATO', fuente='F2', tamano=8.0, color=color_gris)
        doc.texto(col_cant_x, y_txt, 'CANT.', fuente='F2', tamano=8.0, color=color_gris, alinear='center')
        doc.texto(col_punit_x, y_txt, 'P. UNIT.', fuente='F2', tamano=8.0, color=color_gris, alinear='right')
        doc.texto(col_sub_x, y_txt, 'SUBTOTAL', fuente='F2', tamano=8.0, color=color_gris, alinear='right')
        doc.y -= h_cab

    dibujar_cabecera_tabla()

    for det in datos_factura['detalles']:
        lineas_plato = _envolver_texto(det.plato.nombre, 'F2', 9.5, 275.0)
        alto_fila = max(24.0, (len(lineas_plato) * 12.5) + 11.0)
        if doc.asegurar_espacio(alto_fila):
            doc.texto(_MARGEN_X, doc.y - 10.0, f'Factura #{factura.id} (continuación)', fuente='F1', tamano=8.5, color=color_gris)
            doc.y -= 20.0
            dibujar_cabecera_tabla()

        y_base = doc.y - 15.0
        for idx_p, lin_p in enumerate(lineas_plato):
            doc.texto(col_plato_x, y_base - (idx_p * 12.5), lin_p, fuente='F2', tamano=9.5, color=color_texto)

        doc.texto(col_cant_x, y_base, str(det.cantidad), fuente='F1', tamano=9.5, color=color_texto, alinear='center')
        doc.texto(col_punit_x, y_base, f'${det.precio_unitario:.2f}', fuente='F3', tamano=9.5, color=color_texto, alinear='right')
        doc.texto(col_sub_x, y_base, f'${det.subtotal_linea:.2f}', fuente='F4', tamano=9.5, color=color_texto, alinear='right')

        doc.y -= alto_fila
        doc.linea(_MARGEN_X, doc.y, _MARGEN_X + _ANCHO_UTIL, doc.y, color=color_borde, grosor=0.5)

    doc.y -= 16.0

    # --- 4. Cuadro de desglose tributario ---
    des = datos_factura['desglose']
    subtotal_val = Decimal(str(des['subtotal']))
    iva_val = Decimal(str(des['iva']))
    iva_pct = datos_factura['iva_porcentaje']

    alto_caja_tot = 94.0
    doc.asegurar_espacio(alto_caja_tot + 16.0)
    y_caja_inf = doc.y - alto_caja_tot
    doc.rectangulo(
        _MARGEN_X,
        y_caja_inf,
        _ANCHO_UTIL,
        alto_caja_tot,
        relleno=color_fondo,
        borde=color_borde,
        grosor=0.75,
    )

    x_pad_izq = _MARGEN_X + 14.0
    x_pad_der = _MARGEN_X + _ANCHO_UTIL - 14.0

    y_r1 = doc.y - 18.0
    doc.texto(x_pad_izq, y_r1, 'Subtotal (sin IVA) — fn_desglose_pedido', fuente='F1', tamano=9.5, color=color_gris)
    doc.texto(x_pad_der, y_r1, f'${subtotal_val:.2f}', fuente='F3', tamano=9.5, color=color_texto, alinear='right')

    y_r2 = y_r1 - 16.0
    doc.texto(x_pad_izq, y_r2, f'IVA incluido ({iva_pct}%)', fuente='F1', tamano=9.5, color=color_gris)
    doc.texto(x_pad_der, y_r2, f'${iva_val:.2f}', fuente='F3', tamano=9.5, color=color_texto, alinear='right')

    y_sep = y_r2 - 10.0
    doc.linea(x_pad_izq, y_sep, x_pad_der, y_sep, color=color_borde, grosor=0.7)

    y_tot = y_sep - 20.0
    doc.texto(x_pad_izq, y_tot, 'Total facturado', fuente='F2', tamano=11.0, color=color_texto)
    doc.texto(x_pad_der, y_tot, f'${factura.total:.2f}', fuente='F4', tamano=14.0, color=color_primario, alinear='right')

    y_nota = y_tot - 16.0
    doc.texto(
        x_pad_izq,
        y_nota,
        f'Precios de menú incluyen IVA ({iva_pct}%). Base imponible + IVA = Total.',
        fuente='F1',
        tamano=8.0,
        color=color_gris,
    )

    doc.y = y_caja_inf - 20.0

    # --- 5. Desglose de pagos (factura_pago) ---
    pagos = list(datos_factura['pagos'])
    items_pago = [
        (pg.forma_pago.capitalize(), f'${pg.monto:.2f}') for pg in pagos
    ] or [(factura.forma_pago.capitalize(), f'${factura.total:.2f}')]

    doc.asegurar_espacio(26.0 + (len(items_pago) * 28.0))
    doc.texto(_MARGEN_X, doc.y, 'Desglose de pagos', fuente='F2', tamano=10.5, color=color_texto)
    doc.y -= 10.0

    for forma_txt, monto_txt in items_pago:
        doc.asegurar_espacio(30.0)
        h_pago = 24.0
        y_inf_p = doc.y - h_pago
        doc.rectangulo(
            _MARGEN_X,
            y_inf_p,
            _ANCHO_UTIL,
            h_pago,
            relleno=(1.0, 1.0, 1.0),
            borde=color_borde,
            grosor=0.6,
        )
        doc.texto(_MARGEN_X + 12.0, y_inf_p + 8.0, forma_txt, fuente='F2', tamano=9.5, color=color_texto)
        doc.texto(_MARGEN_X + _ANCHO_UTIL - 12.0, y_inf_p + 8.0, monto_txt, fuente='F4', tamano=9.5, color=color_texto, alinear='right')
        doc.y = y_inf_p - 6.0

    # --- 6. Pie ---
    doc.asegurar_espacio(34.0)
    doc.y -= 14.0
    doc.texto(
        _MARGEN_X + (_ANCHO_UTIL / 2.0),
        doc.y,
        'Gracias por su preferencia.',
        fuente='F1',
        tamano=9.0,
        color=color_gris,
        alinear='center',
    )

    return doc.compilar()
