"""
Formularios y validaciones del módulo Mesas.
"""

from django import forms

from nucleo.models import Mesa

ESTADOS_MESA = [
    ('libre', 'Libre'),
    ('ocupada', 'Ocupada'),
    ('reservada', 'Reservada'),
]


class MesaForm(forms.Form):
    """Formulario validado en servidor para crear o editar mesas."""

    numero = forms.IntegerField(
        label='Número de mesa',
        min_value=1,
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'min': '1',
            'placeholder': 'Ej. 13',
            'required': True,
        }),
    )
    capacidad = forms.IntegerField(
        label='Capacidad (personas)',
        min_value=1,
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'min': '1',
            'placeholder': 'Ej. 4',
            'required': True,
        }),
    )
    zona = forms.CharField(
        label='Zona',
        max_length=50,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Ej. Salón Principal o Terraza',
            'list': 'zonas-sugeridas',
            'required': True,
        }),
    )
    estado = forms.ChoiceField(
        label='Estado',
        choices=ESTADOS_MESA,
        initial='libre',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    def __init__(self, *args, mesa_id: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.mesa_id = mesa_id

    def clean_numero(self) -> int:
        numero = self.cleaned_data.get('numero')
        if numero is None or numero <= 0:
            raise forms.ValidationError('El número de mesa debe ser mayor a cero.')
        existe = Mesa.objects.filter(numero=numero)
        if self.mesa_id is not None:
            existe = existe.exclude(id=self.mesa_id)
        if existe.exists():
            raise forms.ValidationError(f'Ya existe una mesa registrada con el número {numero}.')
        return numero

    def clean_capacidad(self) -> int:
        cap = self.cleaned_data.get('capacidad')
        if cap is None or cap <= 0:
            raise forms.ValidationError('La capacidad debe ser mayor a cero.')
        return cap

    def clean_zona(self) -> str:
        zona = (self.cleaned_data.get('zona') or '').strip()
        if not zona:
            raise forms.ValidationError('La zona de la mesa es obligatoria.')
        return zona
