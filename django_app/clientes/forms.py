"""
Formularios y validaciones del módulo Clientes.
"""

import re

from django import forms

from nucleo.models import Persona

_CEDULA_RE = re.compile(r'^[0-9]{10}$')


class ClienteForm(forms.Form):
    """Formulario validado en servidor para crear o editar clientes."""

    nombres = forms.CharField(
        label='Nombres',
        max_length=100,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Ej. Andrea',
            'required': True,
        }),
    )
    apellidos = forms.CharField(
        label='Apellidos',
        max_length=100,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Ej. Cedeño',
            'required': True,
        }),
    )
    documento = forms.CharField(
        label='Cédula',
        max_length=10,
        min_length=10,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': '10 dígitos numéricos',
            'pattern': '[0-9]{10}',
            'maxlength': '10',
            'inputmode': 'numeric',
            'required': True,
        }),
    )
    telefono = forms.CharField(
        label='Teléfono',
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Ej. 0991234567',
        }),
    )
    correo = forms.EmailField(
        label='Correo electrónico',
        max_length=150,
        required=False,
        error_messages={'invalid': 'Ingresa un correo electrónico válido (ejemplo@dominio.com).'},
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': 'Ej. cliente@correo.com (opcional)',
        }),
    )

    def __init__(self, *args, persona_id: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.persona_id = persona_id

    def clean_nombres(self) -> str:
        valor = (self.cleaned_data.get('nombres') or '').strip()
        if not valor:
            raise forms.ValidationError('Los nombres son obligatorios.')
        return valor

    def clean_apellidos(self) -> str:
        valor = (self.cleaned_data.get('apellidos') or '').strip()
        if not valor:
            raise forms.ValidationError('Los apellidos son obligatorios.')
        return valor

    def clean_documento(self) -> str:
        valor = (self.cleaned_data.get('documento') or '').strip()
        if not _CEDULA_RE.match(valor):
            raise forms.ValidationError('La cédula debe tener exactamente 10 dígitos numéricos.')

        existe = Persona.objects.filter(documento=valor)
        if self.persona_id is not None:
            existe = existe.exclude(id=self.persona_id)
        if existe.exists():
            raise forms.ValidationError(f'Ya existe una persona registrada con la cédula {valor}.')
        return valor

    def clean_telefono(self) -> str:
        return (self.cleaned_data.get('telefono') or '').strip()

    def clean_correo(self) -> str:
        return (self.cleaned_data.get('correo') or '').strip().lower()
