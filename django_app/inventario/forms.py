"""
Formularios del módulo Inventario y Cierre Diario (solo administrador).
"""

from decimal import Decimal

from django import forms
from django.utils import timezone

from nucleo.models import Ingrediente


class ReponerIngredienteForm(forms.Form):
    ingrediente_id = forms.ChoiceField(
        label='Ingrediente',
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    cantidad = forms.DecimalField(
        label='Cantidad a reponer',
        min_value=Decimal('0.01'),
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0.01',
                'placeholder': 'Ej. 10.00',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['ingrediente_id'].choices = [
            (str(i.id), f'{i.nombre} ({i.stock_actual} {i.unidad} · mín. {i.stock_minimo})')
            for i in Ingrediente.objects.all().order_by('nombre')
        ]

    def clean_ingrediente_id(self) -> int:
        raw = self.cleaned_data.get('ingrediente_id')
        try:
            iid = int(raw)
        except (TypeError, ValueError):
            raise forms.ValidationError('Selecciona un ingrediente válido.')
        if not Ingrediente.objects.filter(id=iid).exists():
            raise forms.ValidationError('El ingrediente seleccionado no existe.')
        return iid


class CierreDiarioForm(forms.Form):
    fecha = forms.DateField(
        label='Fecha de cierre',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
    )

    def clean_fecha(self):
        fecha = self.cleaned_data.get('fecha')
        hoy = timezone.localdate()
        if fecha and fecha > hoy:
            raise forms.ValidationError('No se puede generar el cierre diario para una fecha futura.')
        return fecha


class IngredienteCrearForm(forms.Form):
    """Formulario de alta de ingrediente (se crea con stock 0 y repone si hay inicial)."""

    nombre = forms.CharField(
        label='Nombre del ingrediente',
        max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Camarón pelado', 'required': True}),
    )
    unidad = forms.CharField(
        label='Unidad de medida',
        max_length=20,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Ej. kg, lb, unid, ml',
            'list': 'unidades-sugeridas',
            'data-autocomplete-tipo': 'unidades',
            'data-autocomplete-min': '0',
            'required': True,
        }),
    )
    stock_minimo = forms.DecimalField(
        label='Stock mínimo',
        min_value=Decimal('0.00'),
        max_digits=10,
        decimal_places=2,
        initial=Decimal('5.00'),
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
    )
    stock_inicial = forms.DecimalField(
        label='Stock inicial (opcional)',
        min_value=Decimal('0.00'),
        max_digits=10,
        decimal_places=2,
        required=False,
        initial=Decimal('0.00'),
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': '0.00'}),
    )

    def clean_nombre(self) -> str:
        nom = (self.cleaned_data.get('nombre') or '').strip()
        if not nom:
            raise forms.ValidationError('El nombre del ingrediente es obligatorio.')
        if Ingrediente.objects.filter(nombre__iexact=nom).exists():
            raise forms.ValidationError(f'Ya existe un ingrediente registrado con el nombre "{nom}".')
        return nom

    def clean_unidad(self) -> str:
        u = (self.cleaned_data.get('unidad') or '').strip()
        if not u:
            raise forms.ValidationError('La unidad de medida es obligatoria.')
        return u

    def clean_stock_inicial(self) -> Decimal:
        val = self.cleaned_data.get('stock_inicial')
        return val if val is not None else Decimal('0.00')


class IngredienteEditarForm(forms.Form):
    """Edición de metadatos del ingrediente sin modificar stock_actual directamente."""

    nombre = forms.CharField(
        label='Nombre del ingrediente',
        max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control', 'required': True}),
    )
    unidad = forms.CharField(
        label='Unidad de medida',
        max_length=20,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'list': 'unidades-sugeridas',
            'data-autocomplete-tipo': 'unidades',
            'data-autocomplete-min': '0',
            'required': True,
        }),
    )
    stock_minimo = forms.DecimalField(
        label='Stock mínimo',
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
            raise forms.ValidationError('El nombre del ingrediente es obligatorio.')
        qs = Ingrediente.objects.filter(nombre__iexact=nom)
        if self.ingrediente_id is not None:
            qs = qs.exclude(id=self.ingrediente_id)
        if qs.exists():
            raise forms.ValidationError(f'Ya existe otro ingrediente con el nombre "{nom}".')
        return nom

    def clean_unidad(self) -> str:
        u = (self.cleaned_data.get('unidad') or '').strip()
        if not u:
            raise forms.ValidationError('La unidad de medida es obligatoria.')
        return u
