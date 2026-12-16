"""
Formularios del módulo Reservas (administrador y mesero).
"""

from django import forms
from django.utils import timezone

from nucleo.models import Cliente, Mesa


class ReservaCrearForm(forms.Form):
    cliente_id = forms.ChoiceField(
        label='Cliente',
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    mesa_id = forms.ChoiceField(
        label='Mesa',
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_res_mesa'}),
    )
    fecha = forms.DateField(
        label='Fecha de reserva',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date', 'id': 'id_res_fecha'}),
    )
    hora_inicio = forms.TimeField(
        label='Hora',
        input_formats=['%H:%M', '%H:%M:%S'],
        widget=forms.TimeInput(attrs={'class': 'form-control', 'type': 'time', 'id': 'id_res_hora'}),
    )
    num_personas = forms.IntegerField(
        label='Número de personas',
        min_value=1,
        max_value=30,
        initial=2,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'max': '30'}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cliente_id'].choices = [
            (str(c.id), f'{c.persona.nombres} {c.persona.apellidos} ({c.persona.documento})')
            for c in Cliente.objects.select_related('persona').order_by('persona__apellidos', 'persona__nombres')
        ]
        self.fields['mesa_id'].choices = [
            (str(m.id), f'Mesa #{m.numero} · {m.zona} (cap. {m.capacidad} · {m.estado})')
            for m in Mesa.objects.all().order_by('numero')
        ]

    def clean_cliente_id(self) -> int:
        raw = self.cleaned_data.get('cliente_id')
        try:
            cid = int(raw)
        except (TypeError, ValueError):
            raise forms.ValidationError('Selecciona un cliente válido.')
        if not Cliente.objects.filter(id=cid).exists():
            raise forms.ValidationError('El cliente seleccionado no existe.')
        return cid

    def clean_mesa_id(self) -> int:
        raw = self.cleaned_data.get('mesa_id')
        try:
            mid = int(raw)
        except (TypeError, ValueError):
            raise forms.ValidationError('Selecciona una mesa válida.')
        if not Mesa.objects.filter(id=mid).exists():
            raise forms.ValidationError('La mesa seleccionada no existe.')
        return mid

    def clean_fecha(self):
        fecha = self.cleaned_data.get('fecha')
        hoy = timezone.localdate()
        if fecha and fecha < hoy:
            raise forms.ValidationError('No se puede reservar en una fecha pasada.')
        return fecha
