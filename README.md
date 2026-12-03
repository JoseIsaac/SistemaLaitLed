# LAITLED

Esqueleto inicial de la plataforma modular LAITLED. Esta versión incluye autenticación,
usuarios, roles, auditoría básica y carga de archivos Excel con validación de estructura.

## Ejecutar con Docker

```powershell
docker compose up --build
```

- Aplicación: http://localhost:5173
- En la red local: `http://<IP-LAN-del-equipo>:5173` (por ejemplo, `http://192.168.101.7:5173`)
- API: http://localhost:8000
- Documentación: http://localhost:8000/docs
- Usuario inicial: `admin`
- Contraseña inicial: `admin123`

Después de iniciar sesión se abre **Dashboard**, actualmente en blanco. El fondo del login usa la imagen de iluminación proporcionada para el proyecto.

El frontend reenvía `/api` a la API mediante el proxy de Vite. El equipo de pruebas puede usar `localhost` o la IP LAN del servidor sin cambiar la configuración del navegador; los clientes deben estar en la misma red y el Firewall de Windows debe permitir el puerto 5173.

## Ejecutar la API localmente

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --env-file ..\.env
```

## Alcance actual

- Inicio y cierre de sesión con sesiones expirables.
- Usuarios activos/inactivos y asignación de roles.
- Correo de acceso para usuarios, contraseñas temporales con cambio obligatorio y restablecimiento por Administrador. “Olvidé mi contraseña” indica contactar al Administrador.
- Permisos por módulo configurables desde **Roles**, con controles separados de Acceso, Consulta y Escritura. Escritura implica Consulta y Acceso; los permisos específicos de Referencias y Cruce se conservan para las acciones particulares del flujo.
- Bitácora de cargas e inicio de sesión.
- Carga `.xlsx` de reportes Mercado Libre u Odoo.
- El reporte Odoo requiere la hoja `Sheet1` con exactamente seis columnas y en este orden: `Referencia de la orden`, `Fecha de la orden`, `Cliente`, `Numero de Venta ML`, `Total` y `Estado`. `Numero de Venta ML` se relaciona con `# de venta` del reporte de Mercado Libre.
- Las filas sin `Numero de Venta ML` se aceptan para poder identificarlas como casos pendientes de revisión.
- El cruce agrupa filas de Mercado Libre por `# de venta`, suma `Total (MXN)` y compara ese importe con `Total` de Odoo. Para paquetes, compara una sola vez el importe de la fila `Paquete de N productos` y agrupa las siguientes N filas como componentes, sin contarlas como ventas independientes. Las corridas conservan SKU, descripción, unidades y precio sugerido unitario de los productos, además de fecha e identificador de envío, para la exportación; los componentes de paquetes también se muestran en los resultados. Los precios sugeridos no sustituyen el importe de la venta en la conciliación.
- En Configuración, cada variante exacta de Estado se asigna a cruce, caso especial o pendiente logístico. Las variantes sin configurar bloquean la corrida; si el texto incluye fechas, cada texto distinto requiere configuración.
- Las corridas muestran en listas separadas las ventas nuevas de Mercado Libre, coincidencias exactas, diferencias de importe, ventas exclusivas de Odoo, estados especiales, registros no comparables y pendientes logísticos. Las diferencias muestran el importe de cada fuente y la diferencia Mercado Libre menos Odoo; los totales se comparan redondeados a dos decimales. Los números de venta conservan ceros iniciales y solo se recortan espacios al inicio y al final.
- Huella SHA-256 para detectar archivos ya cargados.
- Persistencia de lotes y archivos originales.
- Exportación Excel de las ventas nuevas de una corrida en la hoja `Quotations`. Antes de descargar, el usuario puede seleccionar todas las ventas nuevas o elegirlas individualmente; solo se exportan las seleccionadas. El archivo usa el cliente `MERCADO LIBRE P. EN GRAL.`, el almacén `ML Full`, `Uso` `Gastos en general`, la lista de precios `MercadoLibre` y el equipo de ventas `Sitio web`, además de líneas por SKU y el número de venta en `Numero de Venta ML`. En paquetes se exporta una línea por componente usando su cantidad y precio sugerido unitario; los precios no se ajustan para igualar el ingreso total de Mercado Libre. `Customer Reference` combina el SKU de referencia y el identificador de envío cuando está disponible.

## Módulo Referencias

El módulo comparte la autenticación, los usuarios y la asignación de roles existentes. Al iniciar la API se crean los roles faltantes **Vendedor**, **Contabilidad**, **Almacén** y **Consultor** con sus permisos iniciales; el Administrador puede asignarlos desde **Usuarios**. No se crean cuentas de prueba.

- **Vendedor:** crea referencias para cualquiera de los cuatro orígenes, consulta y edita sus pendientes, completa la dirección y puede cancelar una referencia propia pendiente.
- **Contabilidad:** consulta todas las referencias, confirma manualmente el pago cuando la dirección está completa y puede adjuntar/descargar comprobantes opcionales.
- **Almacén:** solo ve datos operativos de referencias pagadas/en proceso; captura paquetería y guía e informa el envío. No recibe montos ni comprobantes.
- **Consultor:** consulta listas e histórico sin acciones de modificación.
- **Administrador:** acceso completo, asignación de vendedor responsable, configuración de paqueterías/motivos/datos bancarios y correcciones excepcionales con motivo.

El flujo es `PENDIENTE → PAGADO → EN_PROCESO_EMBALAJE → ENVIADO`; las cancelaciones conservan el registro y la bitácora. Los códigos tienen consecutivo global anual. Los comprobantes se guardan bajo `UPLOAD_DIR/references`, fuera de las rutas estáticas, y solo son accesibles por endpoint autorizado.

Las tablas nuevas se crean con `Base.metadata.create_all`; las columnas nuevas requeridas por versiones posteriores se incorporan mediante migraciones aditivas al iniciar. Ejecuta las pruebas del backend desde `backend` con `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` y compila el frontend desde `frontend` con `npm run build`.

## Correo de acceso

Configura un SMTP TLS copiando `.env.example` a `.env` y completando `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` y `SMTP_FROM`. Usa `SMTP_USE_SSL=true` para SSL implícito (normalmente puerto 465); para STARTTLS conserva `SMTP_USE_SSL=false` y `SMTP_STARTTLS=true` (normalmente puerto 587). `APP_URL` define el enlace del botón del correo; usa una dirección accesible para los destinatarios y no `localhost` cuando ingresen desde otros equipos. No compartas ni subas `.env` al repositorio.

Los correos de acceso incluyen una versión HTML con el logotipo incrustado y una alternativa de texto plano.

Las cuentas existentes sin correo reciben `joseisaacgarciarivera@gmail.com` al iniciar la API. Las credenciales temporales se envían a ese correo y requieren cambio al primer acceso. Si SMTP no está configurado o falla el envío, el alta no se completa; en un restablecimiento se conservan la contraseña y las sesiones actuales. Configura SMTP antes de crear usuarios o restablecer contraseñas.
