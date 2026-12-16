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
