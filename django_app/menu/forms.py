"""
Formularios y validaciones del módulo Menú y Categorías.
"""

from decimal import Decimal

from django import forms

from nucleo.models import CategoriaMenu


class CategoriaForm(forms.Form):
    """Formulario para crear o editar categorías del menú."""

    nombre = forms.CharField(
        label='Nombre de la categoría',
        max_length=100,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Ej. Desayunos',
            'required': True,
        }),
    )

    def __init__(self, *args, categoria_id: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.categoria_id = categoria_id

    def clean_nombre(self) -> str:
        nombre = (self.cleaned_data.get('nombre') or '').strip()
        if not nombre:
            raise forms.ValidationError('El nombre de la categoría es obligatorio.')

        existe = CategoriaMenu.objects.filter(nombre__iexact=nombre)
        if self.categoria_id is not None:
            existe = existe.exclude(id=self.categoria_id)
        if existe.exists():
            raise forms.ValidationError(f'La categoría "{nombre}" ya existe.')
        return nombre


class PlatoForm(forms.Form):
    """Formulario validado en servidor para crear o editar platos."""

    categoria = forms.ModelChoiceField(
        label='Categoría',
        queryset=CategoriaMenu.objects.all().order_by('id'),
        empty_label='— Seleccionar categoría —',
        widget=forms.Select(attrs={'class': 'form-select', 'required': True}),
    )
    nombre = forms.CharField(
        label='Nombre del plato',
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Ej. Ceviche de Camarón',
            'required': True,
        }),
    )
    descripcion = forms.CharField(
        label='Descripción',
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Descripción breve del plato (opcional)',
        }),
    )
    precio = forms.DecimalField(
        label='Precio (USD)',
        max_digits=10,
        decimal_places=2,
        min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0.01',
            'placeholder': '0.00',
            'required': True,
        }),
    )
    activo = forms.BooleanField(
        label='Disponible para nuevos pedidos',
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def clean_nombre(self) -> str:
        nombre = (self.cleaned_data.get('nombre') or '').strip()
        if not nombre:
            raise forms.ValidationError('El nombre del plato es obligatorio.')
        return nombre

    def clean_descripcion(self) -> str:
        return (self.cleaned_data.get('descripcion') or '').strip()

    def clean_precio(self) -> Decimal:
        precio = self.cleaned_data.get('precio')
        if precio is None or precio <= Decimal('0'):
            raise forms.ValidationError('El precio del plato debe ser mayor a $0.00.')
        return precio
