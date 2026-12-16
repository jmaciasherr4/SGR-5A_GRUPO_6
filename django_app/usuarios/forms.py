"""
Formularios y validaciones del módulo Usuarios y roles (solo administrador).
"""

import re

from django import forms

from nucleo.models import Persona, Rol, Usuario

_DOC_RE = re.compile(r'^\d{10}$')
_USER_RE = re.compile(r'^[a-zA-Z0-9_.-]{3,50}$')


class _UsuarioBaseForm(forms.Form):
    nombres = forms.CharField(
        label='Nombres',
        max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Rosa María'}),
    )
    apellidos = forms.CharField(
        label='Apellidos',
        max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Quimí Torres'}),
    )
    documento = forms.CharField(
        label='Documento de identidad',
        max_length=10,
        widget=forms.TextInput(
            attrs={
                'class': 'form-control font-monospace',
                'placeholder': '10 dígitos numéricos',
                'pattern': r'\d{10}',
                'maxlength': '10',
                'inputmode': 'numeric',
            }
        ),
    )
    telefono = forms.CharField(
        label='Teléfono (opcional)',
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. 0991234567'}),
    )
    username = forms.CharField(
        label='Nombre de usuario',
        max_length=50,
        widget=forms.TextInput(
            attrs={'class': 'form-control', 'placeholder': 'Ej. mesero2', 'autocomplete': 'off'}
        ),
    )
    rol_id = forms.ChoiceField(
        label='Rol',
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    activo = forms.BooleanField(
        label='Usuario activo',
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def __init__(self, *args, persona_id: int | None = None, usuario_id: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.persona_id = persona_id
        self.usuario_id = usuario_id
        self.fields['rol_id'].choices = [
            (str(r.id), r.nombre.capitalize()) for r in Rol.objects.all().order_by('id')
        ]

    def clean_nombres(self) -> str:
        val = (self.cleaned_data.get('nombres') or '').strip()
        if len(val) < 2:
            raise forms.ValidationError('Ingresa los nombres del usuario.')
        return val

    def clean_apellidos(self) -> str:
        val = (self.cleaned_data.get('apellidos') or '').strip()
        if len(val) < 2:
            raise forms.ValidationError('Ingresa los apellidos del usuario.')
        return val

    def clean_documento(self) -> str:
        doc = (self.cleaned_data.get('documento') or '').strip()
        if not _DOC_RE.match(doc):
            raise forms.ValidationError('La cédula debe tener exactamente 10 dígitos numéricos.')
        qs = Persona.objects.filter(documento=doc)
        if self.persona_id is not None:
            qs = qs.exclude(id=self.persona_id)
        if qs.exists():
            raise forms.ValidationError('Ya existe una persona registrada con ese número de documento.')
        return doc

    def clean_telefono(self) -> str:
        return (self.cleaned_data.get('telefono') or '').strip()

    def clean_username(self) -> str:
        user = (self.cleaned_data.get('username') or '').strip()
        if not _USER_RE.match(user):
            raise forms.ValidationError(
                'El usuario debe tener entre 3 y 50 caracteres (letras, números, punto, guion o guion bajo).'
            )
        qs = Usuario.objects.filter(username=user)
        if self.usuario_id is not None:
            qs = qs.exclude(id=self.usuario_id)
        if qs.exists():
            raise forms.ValidationError('Ese nombre de usuario ya está en uso.')
        return user

    def clean_rol_id(self) -> int:
        raw = self.cleaned_data.get('rol_id')
        try:
            rid = int(raw)
        except (TypeError, ValueError):
            raise forms.ValidationError('Selecciona un rol válido.')
        if not Rol.objects.filter(id=rid).exists():
            raise forms.ValidationError('El rol seleccionado no existe.')
        return rid


class UsuarioCrearForm(_UsuarioBaseForm):
    password = forms.CharField(
        label='Contraseña inicial',
        min_length=8,
        max_length=128,
        widget=forms.PasswordInput(
            attrs={'class': 'form-control', 'placeholder': 'Mínimo 8 caracteres', 'autocomplete': 'new-password'}
        ),
    )
    password_confirmacion = forms.CharField(
        label='Confirmar contraseña',
        min_length=8,
        max_length=128,
        widget=forms.PasswordInput(
            attrs={'class': 'form-control', 'placeholder': 'Repite la contraseña', 'autocomplete': 'new-password'}
        ),
    )

    def clean(self):
        datos = super().clean()
        p1 = datos.get('password') or ''
        p2 = datos.get('password_confirmacion') or ''
        if p1 and p2 and p1 != p2:
            self.add_error('password_confirmacion', 'Las contraseñas no coinciden.')
        return datos


class UsuarioEditarForm(_UsuarioBaseForm):
    pass


class RestablecerClaveForm(forms.Form):
    password = forms.CharField(
        label='Nueva contraseña',
        min_length=8,
        max_length=128,
        widget=forms.PasswordInput(
            attrs={'class': 'form-control', 'placeholder': 'Mínimo 8 caracteres', 'autocomplete': 'new-password'}
        ),
    )
    password_confirmacion = forms.CharField(
        label='Confirmar nueva contraseña',
        min_length=8,
        max_length=128,
        widget=forms.PasswordInput(
            attrs={'class': 'form-control', 'placeholder': 'Repite la nueva contraseña', 'autocomplete': 'new-password'}
        ),
    )

    def clean(self):
        datos = super().clean()
        p1 = datos.get('password') or ''
        p2 = datos.get('password_confirmacion') or ''
        if p1 and p2 and p1 != p2:
            self.add_error('password_confirmacion', 'Las contraseñas no coinciden.')
        return datos
