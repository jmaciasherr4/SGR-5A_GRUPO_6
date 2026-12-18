"""
Formularios y validaciones del módulo Mesas.
"""

from django import forms

from mesas.zonas_service import normalizar_nombre_zona, resolver_zona_existente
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
            'data-autocomplete-tipo': 'zonas',
            'data-autocomplete-min': '0',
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
        zona = normalizar_nombre_zona(self.cleaned_data.get('zona') or '')
        if not zona:
            raise forms.ValidationError('La zona de la mesa es obligatoria.')
        if len(zona) > 50:
            raise forms.ValidationError('La zona no puede superar los 50 caracteres.')
        existente, _ = resolver_zona_existente(zona)
        return existente or zona


class ZonaCrearForm(forms.Form):
    """Formulario para crear una nueva zona de mesas sin duplicados."""

    nombre = forms.CharField(
        label='Nombre de la zona',
        max_length=50,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Ej. Salón VIP, Patio Exterior…',
            'maxlength': '50',
            'required': True,
        }),
    )

    def clean_nombre(self) -> str:
        val = normalizar_nombre_zona(self.cleaned_data.get('nombre') or '')
        if not val:
            raise forms.ValidationError('El nombre de la zona es obligatorio.')
        return val


class ZonaRenombrarForm(forms.Form):
    """Formulario para renombrar una zona y actualizar sus mesas asociadas."""

    zona_actual = forms.CharField(max_length=50)
    zona_nueva = forms.CharField(
        label='Nuevo nombre de zona',
        max_length=50,
        widget=forms.TextInput(attrs={'class': 'form-control', 'maxlength': '50', 'required': True}),
    )

    def clean_zona_actual(self) -> str:
        val = normalizar_nombre_zona(self.cleaned_data.get('zona_actual') or '')
        if not val:
            raise forms.ValidationError('La zona actual es obligatoria.')
        return val

    def clean_zona_nueva(self) -> str:
        val = normalizar_nombre_zona(self.cleaned_data.get('zona_nueva') or '')
        if not val:
            raise forms.ValidationError('El nuevo nombre de la zona es obligatorio.')
        return val


class ZonaEliminarForm(forms.Form):
    """Formulario para eliminar una zona o reasignar sus mesas antes de eliminarla."""

    zona_eliminar = forms.CharField(max_length=50)
    zona_destino = forms.CharField(max_length=50, required=False)

    def clean_zona_eliminar(self) -> str:
        val = normalizar_nombre_zona(self.cleaned_data.get('zona_eliminar') or '')
        if not val:
            raise forms.ValidationError('Debes indicar la zona que deseas eliminar.')
        return val

    def clean_zona_destino(self) -> str:
        return normalizar_nombre_zona(self.cleaned_data.get('zona_destino') or '')

    def clean_zona_nueva(self) -> str:
        val = (self.cleaned_data.get('zona_nueva') or '').strip()
        if not val:
            raise forms.ValidationError('El nuevo nombre de zona no puede quedar vacío.')
        return val
