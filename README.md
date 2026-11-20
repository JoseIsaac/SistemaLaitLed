# LAITLED

Esqueleto inicial de la plataforma modular LAITLED. Esta versión incluye autenticación,
usuarios, roles, auditoría básica y carga de archivos Excel con validación de estructura.

## Ejecutar con Docker

```powershell
docker compose up --build
```

- Aplicación: http://localhost:5173
- API: http://localhost:8000
- Documentación: http://localhost:8000/docs
- Usuario inicial: `admin`
- Contraseña inicial: `admin123`

## Ejecutar la API localmente

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## Alcance actual

- Inicio y cierre de sesión con sesiones expirables.
- Usuarios activos/inactivos y asignación de roles.
- Permisos por acción.
- Bitácora de cargas e inicio de sesión.
- Carga `.xlsx` de reportes Mercado Libre u Odoo.
- El reporte Odoo requiere la hoja `Sheet1` con exactamente seis columnas y en este orden: `Referencia de la orden`, `Fecha de la orden`, `Cliente`, `Numero de Venta ML`, `Total` y `Estado`. `Numero de Venta ML` se relaciona con `# de venta` del reporte de Mercado Libre.
- Las filas sin `Numero de Venta ML` se aceptan para poder identificarlas como casos pendientes de revisión.
- El cruce agrupa filas de Mercado Libre por `# de venta`, suma `Total (MXN)` y compara ese importe con `Total` de Odoo.
- En Configuración, cada variante exacta de Estado se asigna a cruce, caso especial o pendiente logístico. Las variantes sin configurar bloquean la corrida; si el texto incluye fechas, cada texto distinto requiere configuración.
- Las ventas nuevas, cambios de importe, estados especiales y pendientes logísticos se muestran en resultados separados; las coincidencias sin cambios se resumen.
- Huella SHA-256 para detectar archivos ya cargados.
- Persistencia de lotes y archivos originales.
- Exportación Excel de las ventas nuevas de una corrida con el diseño de seis columnas esperado por Odoo.
