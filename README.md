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
- El cruce agrupa filas de Mercado Libre por `# de venta`, suma `Total (MXN)` y compara ese importe con `Total` de Odoo. Para paquetes, compara una sola vez el importe de la fila `Paquete de N productos` y agrupa las siguientes N filas como componentes, sin contarlas como ventas independientes. Las corridas conservan SKU, descripción, unidades y precio sugerido unitario de los productos, además de fecha e identificador de envío, para la exportación; los componentes de paquetes también se muestran en los resultados. Los precios sugeridos no sustituyen el importe de la venta en la conciliación.
- En Configuración, cada variante exacta de Estado se asigna a cruce, caso especial o pendiente logístico. Las variantes sin configurar bloquean la corrida; si el texto incluye fechas, cada texto distinto requiere configuración.
- Las corridas muestran en listas separadas las ventas nuevas de Mercado Libre, coincidencias exactas, diferencias de importe, ventas exclusivas de Odoo, estados especiales, registros no comparables y pendientes logísticos. Las diferencias muestran el importe de cada fuente y la diferencia Mercado Libre menos Odoo; los totales se comparan redondeados a dos decimales. Los números de venta conservan ceros iniciales y solo se recortan espacios al inicio y al final.
- Huella SHA-256 para detectar archivos ya cargados.
- Persistencia de lotes y archivos originales.
- Exportación Excel de las ventas nuevas de una corrida con el diseño de seis columnas esperado por Odoo.
