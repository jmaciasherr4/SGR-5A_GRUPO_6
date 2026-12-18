"""
Modelos no administrados (managed = False) generados con inspectdb sobre las
20 tablas existentes en PostgreSQL. Django no crea ni altera estas tablas.
"""

from django.db import models


class Rol(models.Model):
    nombre = models.CharField(unique=True, max_length=50)

    class Meta:
        managed = False
        db_table = 'rol'


class Persona(models.Model):
    nombres = models.CharField(max_length=100)
    apellidos = models.CharField(max_length=100)
    documento = models.CharField(unique=True, max_length=20)
    telefono = models.CharField(max_length=20, blank=True, null=True)
    correo = models.EmailField(max_length=150, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'persona'


class Usuario(models.Model):
    persona = models.ForeignKey(Persona, models.DO_NOTHING)
    username = models.CharField(unique=True, max_length=50)
    password_hash = models.CharField(max_length=255)
    rol = models.ForeignKey(Rol, models.DO_NOTHING)
    activo = models.BooleanField()
    creado_en = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'usuario'


class Cliente(models.Model):
    persona = models.OneToOneField(Persona, models.DO_NOTHING)
    creado_en = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'cliente'


class Mesa(models.Model):
    numero = models.IntegerField(unique=True)
    capacidad = models.IntegerField()
    zona = models.CharField(max_length=50)
    estado = models.CharField(max_length=20)

    class Meta:
        managed = False
        db_table = 'mesa'


class Reserva(models.Model):
    cliente = models.ForeignKey(Cliente, models.DO_NOTHING)
    mesa = models.ForeignKey(Mesa, models.DO_NOTHING)
    fecha = models.DateField()
    hora_inicio = models.TimeField()
    num_personas = models.IntegerField()
    estado = models.CharField(max_length=20)
    asistio = models.BooleanField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'reserva'


class CategoriaMenu(models.Model):
    nombre = models.CharField(unique=True, max_length=100)

    class Meta:
        managed = False
        db_table = 'categoria_menu'


class Plato(models.Model):
    categoria = models.ForeignKey(CategoriaMenu, models.DO_NOTHING)
    nombre = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True, null=True)
    precio = models.DecimalField(max_digits=10, decimal_places=2)
    activo = models.BooleanField()

    class Meta:
        managed = False
        db_table = 'plato'


class Pedido(models.Model):
    mesa = models.ForeignKey(Mesa, models.DO_NOTHING, blank=True, null=True)
    usuario = models.ForeignKey(Usuario, models.DO_NOTHING)
    tipo = models.CharField(max_length=20)
    estado = models.CharField(max_length=20)
    num_comensales = models.IntegerField()
    total = models.DecimalField(max_digits=10, decimal_places=2)
    creado_en = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'pedido'


class DetallePedido(models.Model):
    pedido = models.ForeignKey(Pedido, models.DO_NOTHING)
    plato = models.ForeignKey(Plato, models.DO_NOTHING)
    cantidad = models.IntegerField()
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        managed = False
        db_table = 'detalle_pedido'


class HistorialEstadoPedido(models.Model):
    pedido = models.ForeignKey(Pedido, models.DO_NOTHING)
    estado = models.CharField(max_length=20)
    cambiado_en = models.DateTimeField()
    usuario = models.ForeignKey(Usuario, models.DO_NOTHING)

    class Meta:
        managed = False
        db_table = 'historial_estado_pedido'


class Ingrediente(models.Model):
    nombre = models.CharField(unique=True, max_length=100)
    unidad = models.CharField(max_length=20)
    stock_actual = models.DecimalField(max_digits=10, decimal_places=2)
    stock_minimo = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        managed = False
        db_table = 'ingrediente'


class MovimientoInventario(models.Model):
    ingrediente = models.ForeignKey(Ingrediente, models.DO_NOTHING)
    tipo = models.CharField(max_length=20)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    fecha = models.DateTimeField()
    usuario = models.ForeignKey(Usuario, models.DO_NOTHING)

    class Meta:
        managed = False
        db_table = 'movimiento_inventario'


class PlatoIngrediente(models.Model):
    pk = models.CompositePrimaryKey('plato_id', 'ingrediente_id')
    plato = models.ForeignKey(Plato, models.DO_NOTHING)
    ingrediente = models.ForeignKey(Ingrediente, models.DO_NOTHING)
    cantidad_por_plato = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        managed = False
        db_table = 'plato_ingrediente'


class Factura(models.Model):
    pedido = models.OneToOneField(Pedido, models.DO_NOTHING)
    usuario = models.ForeignKey(Usuario, models.DO_NOTHING)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    forma_pago = models.CharField(max_length=20)
    emitida_en = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'factura'


class FacturaPago(models.Model):
    factura = models.ForeignKey(Factura, models.DO_NOTHING)
    forma_pago = models.CharField(max_length=20)
    monto = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        managed = False
        db_table = 'factura_pago'


class DiaEspecial(models.Model):
    fecha = models.DateField(unique=True)
    nombre = models.CharField(max_length=100)

    class Meta:
        managed = False
        db_table = 'dia_especial'


class AlertaStock(models.Model):
    ingrediente = models.ForeignKey(Ingrediente, models.DO_NOTHING)
    stock_actual = models.DecimalField(max_digits=10, decimal_places=2)
    stock_minimo = models.DecimalField(max_digits=10, decimal_places=2)
    generada_en = models.DateTimeField()
    atendida = models.BooleanField()

    class Meta:
        managed = False
        db_table = 'alerta_stock'


class CierreDiario(models.Model):
    fecha = models.DateField(primary_key=True)
    total_pedidos = models.IntegerField()
    total_ventas = models.DecimalField(max_digits=12, decimal_places=2)
    ticket_promedio = models.DecimalField(max_digits=10, decimal_places=2)
    ventas_efectivo = models.DecimalField(max_digits=12, decimal_places=2)
    ventas_tarjeta = models.DecimalField(max_digits=12, decimal_places=2)
    ventas_transferencia = models.DecimalField(max_digits=12, decimal_places=2)
    generado_en = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'cierre_diario'


class Configuracion(models.Model):
    clave = models.CharField(primary_key=True, max_length=60)
    valor = models.TextField()
    tipo = models.CharField(max_length=20)
    grupo = models.CharField(max_length=20)
    etiqueta = models.CharField(max_length=100)
    orden = models.IntegerField()
    actualizado_en = models.DateTimeField()
    actualizado_por = models.ForeignKey(
        Usuario, models.DO_NOTHING, db_column='actualizado_por', blank=True, null=True
    )

    class Meta:
        managed = False
        db_table = 'configuracion'


class LandingModulo(models.Model):
    orden = models.IntegerField()
    titulo = models.CharField(max_length=80)
    descripcion = models.CharField(max_length=250)
    icono = models.CharField(max_length=40)
    visible = models.BooleanField()
    actualizado_en = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'landing_modulo'
