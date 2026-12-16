"""
Formularios y validaciones del módulo Administración y Configuración (solo administrador).
"""

import re
from decimal import Decimal

from django import forms

from nucleo.configuracion import ICONOS_BI_CATALOGO
from nucleo.models import DiaEspecial, Ingrediente, Plato

COLOR_HEX_RE = re.compile(r'^#[0-9a-fA-F]{6}$')
FORMATOS_IMAGEN_PERMITIDOS = {'PNG': '.png', 'JPEG': '.jpg', 'WEBP': '.webp'}
MAX_IMAGEN_BYTES = 2 * 1024 * 1024  # 2 MB


class ConfigImagenUploadForm(forms.Form):
    """Valida imagen subida mediante ImageField + Pillow, formato PNG/JPG/WEBP y máx 2 MB."""

    archivo = forms.ImageField(required=True)

    def clean_archivo(self):
        archivo = self.cleaned_data.get('archivo')
        if archivo is None:
            raise forms.ValidationError('Debes seleccionar un archivo de imagen válido.')
        if archivo.size > MAX_IMAGEN_BYTES:
            raise forms.ValidationError('La imagen supera el tamaño máximo permitido de 2 MB.')
        img = getattr(archivo, 'image', None)
        formato = (getattr(img, 'format', None) or '').upper()
        if formato not in FORMATOS_IMAGEN_PERMITIDOS:
            raise forms.ValidationError('Formato no permitido. Usa únicamente PNG, JPG o WEBP.')
        return archivo


class LandingModuloForm(forms.Form):
    """Formulario para crear o editar tarjetas de módulos de la landing pública."""

    titulo = forms.CharField(
        label='Título',
        max_length=80,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Mesas y pedidos'}),
    )
    descripcion = forms.CharField(
        label='Descripción',
        max_length=250,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Breve descripción del módulo...'}),
    )
    icono = forms.ChoiceField(
        label='Ícono (Bootstrap Icons)',
        choices=ICONOS_BI_CATALOGO,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    orden = forms.IntegerField(
        label='Orden de aparición',
        min_value=0,
        max_value=999,
        initial=1,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'max': '999'}),
    )
    visible = forms.BooleanField(
        label='Visible en la landing',
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def clean_titulo(self) -> str:
        val = (self.cleaned_data.get('titulo') or '').strip()
        if not val:
            raise forms.ValidationError('El título es obligatorio.')
        return val

    def clean_descripcion(self) -> str:
        val = (self.cleaned_data.get('descripcion') or '').strip()
        if not val:
            raise forms.ValidationError('La descripción es obligatoria.')
        return val


class IngredienteForm(forms.Form):
    nombre = forms.CharField(
        label='Nombre del ingrediente',
        max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Arroz blanco'}),
    )
    unidad = forms.CharField(
        label='Unidad de medida',
        max_length=20,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. kg, lb, unid, ml'}),
    )
    stock_actual = forms.DecimalField(
        label='Stock inicial / actual',
        min_value=Decimal('0.00'),
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
    )
    stock_minimo = forms.DecimalField(
        label='Stock mínimo de alerta',
        min_value=Decimal('0.00'),
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
    )

    def __init__(self, *args, ingrediente_id: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.ingrediente_id = ingrediente_id

    def clean_nombre(self) -> str:
        nom = (self.cleaned_data.get('nombre') or '').strip()
        if not nom:
            raise forms.ValidationError('El nombre es obligatorio.')
        qs = Ingrediente.objects.filter(nombre__iexact=nom)
        if self.ingrediente_id is not None:
            qs = qs.exclude(id=self.ingrediente_id)
        if qs.exists():
            raise forms.ValidationError('Ya existe un ingrediente con ese nombre.')
        return nom

    def clean_unidad(self) -> str:
        u = (self.cleaned_data.get('unidad') or '').strip()
        if not u:
            raise forms.ValidationError('La unidad es obligatoria.')
        return u


class RecetaItemForm(forms.Form):
    plato_id = forms.ChoiceField(
        label='Plato',
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    ingrediente_id = forms.ChoiceField(
        label='Ingrediente',
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    cantidad_por_plato = forms.DecimalField(
        label='Cantidad por plato',
        min_value=Decimal('0.01'),
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['plato_id'].choices = [
            (str(p.id), f"{p.nombre}{' (inactivo)' if not p.activo else ''}")
            for p in Plato.objects.all().order_by('nombre')
        ]
        self.fields['ingrediente_id'].choices = [
            (str(i.id), f'{i.nombre} ({i.unidad})')
            for i in Ingrediente.objects.all().order_by('nombre')
        ]


class DiaEspecialForm(forms.Form):
    fecha = forms.DateField(
        label='Fecha',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
    )
    nombre = forms.CharField(
        label='Motivo o nombre del día especial',
        max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Día de la Madre, Feriado local'}),
    )

    def __init__(self, *args, dia_id: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.dia_id = dia_id

    def clean_fecha(self):
        fecha = self.cleaned_data.get('fecha')
        qs = DiaEspecial.objects.filter(fecha=fecha)
        if self.dia_id is not None:
            qs = qs.exclude(id=self.dia_id)
        if qs.exists():
            raise forms.ValidationError('Ya existe un día especial registrado en esa fecha.')
        return fecha

    def clean_nombre(self) -> str:
        nom = (self.cleaned_data.get('nombre') or '').strip()
        if not nom:
            raise forms.ValidationError('Ingresa el nombre del día especial.')
        return nom
