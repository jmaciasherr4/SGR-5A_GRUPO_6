-- ============================================================================
-- database/cambios/01_configuracion_sistema.sql
-- Tablas para que el ADMINISTRADOR configure el sistema desde la aplicación:
--   * configuracion  : pares clave/valor (nombre del restaurante, textos de la
--                      landing, contacto, colores, logo, parámetros como el IVA)
--   * landing_modulo : tarjetas de módulos que se muestran en la landing page
-- Es idempotente (se puede ejecutar varias veces). No agrega funciones, disparadores,
-- cursores, vistas ni procedimientos: los 50 elementos programables no cambian.
-- Ejecutar DESPUÉS de 01_schema.sql y 02_datos_base.sql.
-- ============================================================================

CREATE TABLE IF NOT EXISTS configuracion (
    clave VARCHAR(60) PRIMARY KEY,
    valor TEXT NOT NULL DEFAULT '',
    tipo VARCHAR(20) NOT NULL DEFAULT 'texto'
        CHECK (tipo IN ('texto', 'texto_largo', 'numero', 'color', 'imagen', 'booleano')),
    grupo VARCHAR(20) NOT NULL
        CHECK (grupo IN ('general', 'landing', 'contacto', 'apariencia', 'parametros')),
    etiqueta VARCHAR(100) NOT NULL,
    orden INT NOT NULL DEFAULT 0,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actualizado_por INT NULL REFERENCES usuario(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS landing_modulo (
    id SERIAL PRIMARY KEY,
    orden INT NOT NULL DEFAULT 0,
    titulo VARCHAR(80) NOT NULL,
    descripcion VARCHAR(250) NOT NULL,
    icono VARCHAR(40) NOT NULL DEFAULT 'bi-grid',
    visible BOOLEAN NOT NULL DEFAULT TRUE,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_landing_modulo_orden ON landing_modulo(orden);
CREATE INDEX IF NOT EXISTS idx_configuracion_grupo ON configuracion(grupo, orden);

-- Valores iniciales (si ya existen, no se sobrescriben)
INSERT INTO configuracion (clave, valor, tipo, grupo, etiqueta, orden) VALUES
    ('nombre_restaurante',  'Sistema de Gestión de Restaurante', 'texto',       'general',    'Nombre del sistema o restaurante', 1),
    ('eslogan',             'Pedidos, cocina y caja en un solo lugar', 'texto',  'general',    'Eslogan', 2),
    ('logo',                '', 'imagen',      'general',    'Logo (PNG, JPG o WEBP, máx. 2 MB)', 3),
    ('landing_titulo',      'Administra tu restaurante de forma simple', 'texto', 'landing',    'Título principal', 1),
    ('landing_subtitulo',   'Coordina usuarios, clientes, mesas, menú, pedidos, cocina y caja desde una sola plataforma.', 'texto_largo', 'landing', 'Subtítulo', 2),
    ('landing_boton',       'Ingresar', 'texto', 'landing', 'Texto del botón de ingreso', 3),
    ('landing_imagen',      '', 'imagen',      'landing',    'Imagen principal (PNG, JPG o WEBP, máx. 2 MB)', 4),
    ('landing_pie',         'Proyecto integrador UTEQ', 'texto', 'landing', 'Texto del pie de página', 5),
    ('contacto_telefono',   '', 'texto', 'contacto', 'Teléfono', 1),
    ('contacto_correo',     '', 'texto', 'contacto', 'Correo electrónico', 2),
    ('contacto_direccion',  '', 'texto', 'contacto', 'Dirección', 3),
    ('contacto_horario',    '', 'texto', 'contacto', 'Horario de atención', 4),
    ('color_primario',      '#633490', 'color', 'apariencia', 'Color primario', 1),
    ('color_oscuro',        '#401f6c', 'color', 'apariencia', 'Color oscuro (botones y títulos)', 2),
    ('color_acento',        '#955dc4', 'color', 'apariencia', 'Color de acento', 3),
    ('color_fondo',         '#f4edf8', 'color', 'apariencia', 'Color de fondo', 4),
    ('iva_porcentaje',      '15', 'numero', 'parametros', 'IVA (%) para el desglose de facturas', 1),
    ('minutos_alerta_pedido','20', 'numero', 'parametros', 'Minutos para marcar un pedido como demorado en cocina', 2),
    ('dias_proyeccion_stock','14', 'numero', 'parametros', 'Días de historial para proyectar el consumo de ingredientes', 3)
ON CONFLICT (clave) DO NOTHING;

INSERT INTO landing_modulo (orden, titulo, descripcion, icono)
SELECT v.orden, v.titulo, v.descripcion, v.icono
FROM (VALUES
    (1, 'Clientes',           'Registro y consulta de clientes con su historial de reservas.', 'bi-people'),
    (2, 'Mesas y reservas',   'Estado de las mesas en tiempo real y reservas por fecha y hora.', 'bi-grid-3x3-gap'),
    (3, 'Menú',               'Platos y categorías, con control de disponibilidad y precios.', 'bi-journal-text'),
    (4, 'Pedidos',            'Toma de pedidos por mesa o para llevar, con total automático.', 'bi-receipt'),
    (5, 'Cocina',             'Tablero con los pedidos pendientes, en preparación y listos.', 'bi-fire'),
    (6, 'Caja y facturación', 'Cobro de pedidos entregados, formas de pago y cierre diario.', 'bi-cash-coin')
) AS v(orden, titulo, descripcion, icono)
WHERE NOT EXISTS (SELECT 1 FROM landing_modulo);
