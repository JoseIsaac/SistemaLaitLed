import hashlib
import io
import json
import logging
import os
import re
import secrets
import shutil
import tempfile
import uuid
import unicodedata
from datetime import datetime, timedelta
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from starlette.background import BackgroundTask
from fastapi.responses import StreamingResponse
from fastapi.responses import FileResponse
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from passlib.context import CryptContext
from sqlalchemy import func
from sqlalchemy import inspect, text
from sqlalchemy import String, cast, or_, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as DbSession

from .database import Base, SessionLocal, engine, get_db
from .mailer import MailDeliveryError, MailerConfigurationError, send_temporary_password
from .models import (
    AuditLog,
    BatchStatusVariant,
    ExportedSale,
    ImportBatch,
    MercadoLibreStatusRule,
    ReconRun,
    ReconRunResult,
    Role,
    Session,
    User,
)
from .models import (
    ReferenceCatalog,
    ReferenceChange,
    ReferenceCounter,
    ReferencePaymentProof,
    ShippingReference,
)
from .reconciliation import (
    UnconfiguredStatusError,
    ensure_statuses_configured,
    normalize_sale_number,
    reconcile_sales,
)
from .schemas import (
    LoginRequest,
    MercadoLibreStatusRulesUpdate,
    PasswordChange,
    RoleCreate,
    RoleUpdate,
    UserCreate,
    UserUpdate,
)
from .schemas import RunExportRequest
from .schemas import (
    ReferenceCatalogUpdate,
    ReferenceCorrection,
    ReferenceCreate,
    ReferencePacking,
    ReferenceReason,
    ReferenceUpdate,
)


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
logger = logging.getLogger(__name__)
LEGACY_USER_EMAIL = "joseisaacgarciarivera@gmail.com"
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "./uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))
EXPORT_QUERY_BATCH_SIZE = 1000
REFERENCE_UPLOAD_DIR = UPLOAD_DIR / "references"
MAX_REFERENCE_PROOF_BYTES = 5 * 1024 * 1024
REFERENCE_ORIGINS = {
    "Mercado Libre": "ML",
    "Amazon": "AM",
    "Tienda Digital": "TD",
    "TikTok": "TT",
}
REFERENCE_STATUSES = {"PENDIENTE", "PAGADO", "EN_PROCESO_EMBALAJE", "ENVIADO", "CANCELADO"}
REFERENCE_ROLE_PERMISSIONS = {
    "Vendedor": [
        "referencias.ver_propias",
        "referencias.crear",
        "referencias.editar_propia",
        "referencias.cancelar_propia",
        "referencias.ticket_propio",
    ],
    "Contabilidad": [
        "referencias.ver_todas",
        "referencias.confirmar_pago",
        "referencias.comprobantes",
        "referencias.bitacora",
    ],
    "Almacén": [
        "referencias.ver_operacion",
        "referencias.iniciar_embalaje",
        "referencias.confirmar_envio",
        "referencias.bitacora_operativa",
    ],
    "Consultor": [
        "referencias.ver_todas",
        "referencias.historico",
        "referencias.bitacora",
    ],
}
ROLE_PERMISSION_MODULES = [
    {
        "id": "cruce",
        "name": "Cruce de ventas",
        "admin_only": False,
        "actions": [
            {"id": "access", "label": "Acceso"},
            {"id": "read", "label": "Consulta"},
            {"id": "write", "label": "Escritura"},
        ],
        "specific_permissions": [
            {"id": "cargas.ver", "label": "Consultar cargas"},
            {"id": "cargas.subir", "label": "Subir y eliminar cargas"},
            {"id": "cruce.ver", "label": "Consultar, ejecutar y eliminar corridas"},
        ],
    },
    {
        "id": "referencias",
        "name": "Referencias",
        "admin_only": False,
        "actions": [
            {"id": "access", "label": "Acceso"},
            {"id": "read", "label": "Consulta"},
            {"id": "write", "label": "Escritura"},
        ],
        "specific_permissions": [
            {"id": "referencias.ver_propias", "label": "Consultar propias"},
            {"id": "referencias.ver_todas", "label": "Consultar todas"},
            {"id": "referencias.ver_operacion", "label": "Consultar operación de almacén"},
            {"id": "referencias.historico", "label": "Consultar histórico"},
            {"id": "referencias.crear", "label": "Crear referencias"},
            {"id": "referencias.editar_propia", "label": "Editar propias"},
            {"id": "referencias.cancelar_propia", "label": "Cancelar propias"},
            {"id": "referencias.ticket_propio", "label": "Imprimir ticket propio"},
            {"id": "referencias.confirmar_pago", "label": "Confirmar pagos"},
            {"id": "referencias.comprobantes", "label": "Gestionar comprobantes"},
            {"id": "referencias.bitacora", "label": "Consultar bitácora"},
            {"id": "referencias.iniciar_embalaje", "label": "Iniciar embalaje"},
            {"id": "referencias.confirmar_envio", "label": "Confirmar envíos"},
            {"id": "referencias.bitacora_operativa", "label": "Consultar bitácora operativa"},
        ],
    },
    {
        "id": "configuracion",
        "name": "Configuración",
        "admin_only": False,
        "actions": [
            {"id": "access", "label": "Acceso"},
            {"id": "read", "label": "Consulta"},
            {"id": "write", "label": "Escritura"},
        ],
        "specific_permissions": [],
    },
    {
        "id": "usuarios",
        "name": "Usuarios",
        "admin_only": True,
        "actions": [],
        "specific_permissions": [],
    },
    {
        "id": "roles",
        "name": "Roles",
        "admin_only": True,
        "actions": [],
        "specific_permissions": [],
    },
]
DEFAULT_REFERENCE_CATALOG = {
    "origins": list(REFERENCE_ORIGINS),
    "carriers": ["DHL", "Estafeta", "FedEx", "Paquetexpress", "Otro"],
    "cancellation_reasons": ["Cliente desistió", "Venta cancelada", "Error de captura", "Otro"],
    "bank_name": "",
    "account_number": "",
    "clabe": "",
    "account_holder": "",
}

ODOO_COLUMNS = [
    "Referencia de la orden",
    "Fecha de la orden",
    "Cliente",
    "Numero de Venta ML",
    "Total",
    "Estado",
]

QUOTATION_COLUMNS = [
    "Customer*",
    "Order Date",
    "Expiration",
    "Payment Terms",
    "Order Lines/Products*",
    "Order Lines/Quantity",
    "Order Lines/Unit Price",
    "Order Lines/Taxes",
    "Sales Team",
    "Vendedor",
    "Almacén",
    "Uso",
    "Lista de precios",
    "Customer Reference",
    "Comprador de ML",
    "Tags",
    "Numero de Venta ML",
]

MERCADO_LIBRE_COLUMNS = [
    "# de venta",
    "Fecha de venta",
    "Depósito",
    "Estado",
    "Descripción del estado",
    "Modelo de venta",
    "Paquete de varios productos",
    "Pertenece a un kit",
    "Unidades",
    "Ingresos por productos (MXN)",
    "Cargo por venta e impuestos (MXN)",
    "Ingresos por envío (MXN)",
    "Costos de envío (MXN)",
    "Costo de envío basado en medidas y peso declarados",
    "Cargo por diferencias en medidas y peso del paquete",
    "Descuentos y bonificaciones",
    "Anulaciones y reembolsos (MXN)",
    "Total (MXN)",
    "Orden de compra",
    "Venta por publicidad",
    "SKU",
    "# de publicación",
    "Tienda oficial",
    "Título de la publicación",
    "Variante",
    "Precio unitario para venta directa / Precio sugerido para reventa (MXN)",
    "Tipo de publicación",
    "Factura adjunta",
    "Datos personales o de empresa",
    "Tipo y número de documento",
    "Dirección",
    "Tipo de contribuyente",
    "CFDI",
    "Tipo de usuario",
    "Régimen Fiscal",
    "Comprador",
    "Negocio",
    "IFE",
    "Domicilio",
    "Municipio/Alcaldía",
    "Estado",
    "Código postal",
    "País",
    "Forma de entrega",
    "Fecha en camino",
    "Fecha entregado",
    "Transportista",
    "Identificador de envío",
    "Número de seguimiento",
    "URL de seguimiento",
    "Unidades",
    "Forma de entrega",
    "Fecha en camino",
    "Fecha entregado",
    "Transportista",
    "Número de seguimiento",
    "URL de seguimiento",
    "Revisado por Mercado Libre",
    "Fecha de revisión",
    "Dinero a favor",
    "Resultado",
    "Destino",
    "Motivo del resultado",
    "Unidades",
    "Reclamo abierto",
    "Reclamo cerrado",
    "Con mediación",
]

INVALID_FILE_STRUCTURE = "El archivo seleccionado no cuenta con la estructura establecida."
UNCONFIGURED_STATUS_MESSAGE = "Hay variantes de Estado sin configurar. Vaya a Configuración y asigna una acción a cada variante antes de cruzar."
PACKAGE_STATUS_PATTERN = re.compile(r"^Paquete de ([1-9]\d*) productos?$", re.IGNORECASE)
PACKAGE_HEADER_FILL = "FFB7B7B7"
PACKAGE_HEADER_UNITS_FILL = "FFF4CCCC"
PACKAGE_COMPONENT_FILL = "FFF3F3F3"

app = FastAPI(title="LAITLED API", version="1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def permissions(role_list):
    result = set()
    for role in role_list:
        result.update(json.loads(role.permissions))
    return sorted(result)


def public_user(user: User):
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "email": user.email,
        "active": user.active,
        "must_change_password": user.must_change_password,
        "roles": [{"id": role.id, "name": role.name} for role in user.roles],
        "permissions": permissions(user.roles),
    }


def is_admin_user(user: User) -> bool:
    role_names = {role.name.casefold() for role in user.roles}
    return "admin" in role_names or "administrador" in role_names or "admin" in permissions(user.roles)


def has_module_permission(user: User, module_id: str, action: str) -> bool:
    if is_admin_user(user):
        return True
    available = set(permissions(user.roles))
    module_permissions = {
        level: f"module.{module_id}.{level}"
        for level in ("access", "read", "write")
    }
    if action == "access" and available.intersection(module_permissions.values()):
        return True
    if action == "read" and available.intersection(
        {module_permissions["read"], module_permissions["write"]}
    ):
        return True
    if action == "write" and module_permissions["write"] in available:
        return True
    return False


def require_module_permission(
    module_id: str,
    action: str,
    user: User,
    legacy_permissions: tuple[str, ...] = (),
):
    if has_module_permission(user, module_id, action):
        return
    if not is_admin_user(user) and set(legacy_permissions).intersection(permissions(user.roles)):
        return
    raise HTTPException(status_code=403, detail="No tiene permiso para realizar esta acción")


def normalize_role_permissions(role_permissions: list[str]) -> list[str]:
    normalized = set(role_permissions)
    for module in ROLE_PERMISSION_MODULES:
        if module["admin_only"]:
            continue
        prefix = f"module.{module['id']}."
        if f"{prefix}write" in normalized:
            normalized.add(f"{prefix}read")
            normalized.add(f"{prefix}access")
        elif f"{prefix}read" in normalized:
            normalized.add(f"{prefix}access")
    return sorted(normalized)


def add_audit(db: DbSession, user_id: str | None, action: str, detail: str = ""):
    db.add(AuditLog(user_id=user_id, action=action, detail=detail))


def find_exported_sales(db: DbSession, company_id: str, sale_numbers: list[str]):
    normalized_numbers = {
        normalize_sale_number(sale_number)
        for sale_number in sale_numbers
        if normalize_sale_number(sale_number)
    }
    if not normalized_numbers:
        return {}
    rows = []
    numbers = list(normalized_numbers)
    for start in range(0, len(numbers), EXPORT_QUERY_BATCH_SIZE):
        rows.extend(
            db.query(ExportedSale.sale_number, ExportedSale.exported_at).filter(
                ExportedSale.company_id == company_id,
                ExportedSale.sale_number.in_(numbers[start:start + EXPORT_QUERY_BATCH_SIZE]),
            ).all()
        )
    return {sale_number: exported_at for sale_number, exported_at in rows}


def load_selected_run_results(
    db: DbSession,
    run_id: str,
    category: str,
    result_ids: list[str],
    lock_rows: bool = False,
):
    results = []
    query = db.query(ReconRunResult).filter(
        ReconRunResult.run_id == run_id,
        ReconRunResult.category == category,
    )
    for start in range(0, len(result_ids), EXPORT_QUERY_BATCH_SIZE):
        batch_query = query.filter(
            ReconRunResult.id.in_(result_ids[start:start + EXPORT_QUERY_BATCH_SIZE])
        )
        if lock_rows:
            batch_query = batch_query.with_for_update()
        results.extend(batch_query.all())
    return sorted(results, key=lambda item: (item.sale_number or "", item.id))


def run_result_category(item: ReconRunResult) -> str:
    if item.category != "special":
        return item.category
    reason = item.reason or ""
    if reason.startswith("El Total de Mercado Libre no coincide"):
        return "amount_mismatch"
    if (
        reason.startswith("La fila de Mercado Libre no tiene # de venta")
        or reason.startswith("Uno o más valores de Total (MXN) están vacíos")
        or reason.startswith("El Total de Odoo está vacío o no es numérico")
        or reason.startswith("Numero de Venta ML está duplicado")
    ):
        return "non_comparable"
    return item.category


def backfill_exported_sales(db: DbSession):
    existing_sales = {
        (company_id, sale_number)
        for company_id, sale_number in db.query(
            ExportedSale.company_id,
            ExportedSale.sale_number,
        ).all()
    }
    legacy_exports = db.query(
        ReconRun.company_id,
        ReconRunResult.sale_number,
        ReconRunResult.run_id,
        ReconRunResult.exported_at,
    ).join(
        ReconRun,
        ReconRun.id == ReconRunResult.run_id,
    ).filter(
        ReconRunResult.exported_at.isnot(None),
        ReconRunResult.sale_number.isnot(None),
    ).order_by(
        ReconRunResult.exported_at,
    ).all()
    for company_id, sale_number, run_id, exported_at in legacy_exports:
        sale_number = normalize_sale_number(sale_number)
        key = (company_id, sale_number)
        if not sale_number or key in existing_sales:
            continue
        db.add(
            ExportedSale(
                company_id=company_id,
                sale_number=sale_number,
                source_run_id=run_id,
                exported_at=exported_at,
            )
        )
        existing_sales.add(key)
    db.commit()


def require_user(
    request: Request,
    authorization: str = Header(default="", alias="Authorization"),
    db: DbSession = Depends(get_db),
):
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Sesión requerida")
    token = authorization.removeprefix("Bearer ").strip()
    session = db.query(Session).filter(Session.id == token).first()
    if not session or session.expires_at < datetime.utcnow():
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")
    user = db.query(User).filter(User.id == session.user_id).first()
    if not user or not user.active:
        raise HTTPException(status_code=401, detail="Usuario inactivo")
    if user.must_change_password and request.url.path not in {
        "/api/v1/auth/me",
        "/api/v1/auth/change-password",
    }:
        raise HTTPException(status_code=403, detail="Debe cambiar su contraseña temporal para continuar")
    return user


def require_permission(permission: str, user: User):
    if is_admin_user(user):
        return
    available = set(permissions(user.roles))
    if permission in available:
        return
    if permission in {"referencias.crear", "referencias.editar_propia"} and has_module_permission(
        user,
        "referencias",
        "write",
    ):
        return
    if permission not in available:
        raise HTTPException(status_code=403, detail="No tiene permiso para realizar esta acción")


def ensure_reference_roles(db: DbSession):
    for role_name, role_permissions in REFERENCE_ROLE_PERMISSIONS.items():
        role = db.query(Role).filter(func.lower(Role.name) == role_name.lower()).first()
        if not role:
            db.add(Role(name=role_name, permissions=json.dumps(role_permissions)))


def ensure_recon_package_details_column(database_engine):
    table_name = ReconRunResult.__tablename__
    inspector = inspect(database_engine)
    if table_name not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    if "package_details" in columns:
        return
    with database_engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN package_details TEXT"))


def ensure_recon_export_details_column(database_engine):
    table_name = ReconRunResult.__tablename__
    inspector = inspect(database_engine)
    if table_name not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    if "export_details" in columns:
        return
    with database_engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN export_details TEXT"))


def ensure_recon_exported_at_column(database_engine):
    table_name = ReconRunResult.__tablename__
    inspector = inspect(database_engine)
    if table_name not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    if "exported_at" in columns:
        return
    with database_engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN exported_at TIMESTAMP"))


def ensure_user_auth_columns(database_engine):
    table_name = User.__tablename__
    inspector = inspect(database_engine)
    if table_name not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    with database_engine.begin() as connection:
        if "email" not in columns:
            connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN email VARCHAR"))
        if "must_change_password" not in columns:
            connection.execute(
                text(
                    f"ALTER TABLE {table_name} "
                    "ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
        connection.execute(
            text(
                f"UPDATE {table_name} SET email = :email "
                "WHERE email IS NULL OR TRIM(email) = ''"
            ),
            {"email": LEGACY_USER_EMAIL},
        )


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)
    ensure_user_auth_columns(engine)
    ensure_recon_package_details_column(engine)
    ensure_recon_export_details_column(engine)
    ensure_recon_exported_at_column(engine)
    db = SessionLocal()
    try:
        backfill_exported_sales(db)
        admin_role = db.query(Role).filter(Role.name == "Administrador").first()
        if not admin_role:
            admin_role = Role(name="Administrador", permissions=json.dumps(["admin"]))
            db.add(admin_role)
            db.flush()
        operator_role = db.query(Role).filter(Role.name == "Operador").first()
        if not operator_role:
            operator_role = Role(
                name="Operador",
                permissions=json.dumps(["cargas.ver", "cargas.subir", "cruce.ver"]),
            )
            db.add(operator_role)
            db.flush()
        ensure_reference_roles(db)
        admin = db.query(User).filter(User.username == "admin").first()
        if not admin:
            admin = User(
                username="admin",
                full_name="Administrador",
                email=LEGACY_USER_EMAIL,
                password_hash=pwd_context.hash("admin123"),
                active=True,
                roles=[admin_role],
            )
            db.add(admin)
        db.commit()
    finally:
        db.close()


@app.post("/api/v1/auth/login")
def login(payload: LoginRequest, db: DbSession = Depends(get_db)):
    user = db.query(User).filter(User.username == payload.username.strip()).first()
    if not user or not user.active or not pwd_context.verify(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")
    token = str(uuid.uuid4())
    db.add(Session(id=token, user_id=user.id, expires_at=datetime.utcnow() + timedelta(hours=8)))
    add_audit(db, user.id, "auth.login", "Inicio de sesión")
    db.commit()
    return {"token": token, "user": public_user(user)}


@app.get("/api/v1/auth/me")
def me(user: User = Depends(require_user)):
    return public_user(user)


@app.post("/api/v1/auth/change-password")
def change_temporary_password(
    payload: PasswordChange,
    authorization: str = Header(default="", alias="Authorization"),
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    if not user.must_change_password:
        raise HTTPException(status_code=400, detail="No hay una contraseña temporal pendiente de cambio")
    if pwd_context.verify(payload.new_password, user.password_hash):
        raise HTTPException(status_code=422, detail="La nueva contraseña debe ser diferente")
    current_token = authorization.removeprefix("Bearer ").strip()
    user.password_hash = pwd_context.hash(payload.new_password)
    user.must_change_password = False
    db.query(Session).filter(
        Session.user_id == user.id,
        Session.id != current_token,
    ).delete(synchronize_session=False)
    add_audit(db, user.id, "auth.password_changed", "Se cambió la contraseña temporal")
    db.commit()
    return public_user(user)


@app.post("/api/v1/auth/logout")
def logout(authorization: str = Header(default="", alias="Authorization"), db: DbSession = Depends(get_db)):
    token = authorization.removeprefix("Bearer ").strip()
    db.query(Session).filter(Session.id == token).delete()
    db.commit()
    return {"ok": True}


@app.get("/api/v1/roles")
def list_roles(db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    return [{"id": role.id, "name": role.name, "permissions": json.loads(role.permissions)} for role in db.query(Role).order_by(Role.name)]


@app.get("/api/v1/permissions/modules")
def list_permission_modules(user: User = Depends(require_user)):
    require_permission("admin", user)
    return ROLE_PERMISSION_MODULES


@app.post("/api/v1/roles", status_code=201)
def create_role(payload: RoleCreate, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    normalized_permissions = normalize_role_permissions(payload.permissions)
    role = Role(name=payload.name.strip(), permissions=json.dumps(normalized_permissions))
    db.add(role)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe un rol con ese nombre")
    add_audit(db, user.id, "roles.create", role.name)
    db.commit()
    return {"id": role.id, "name": role.name, "permissions": normalized_permissions}


@app.patch("/api/v1/roles/{role_id}")
def update_role(role_id: str, payload: RoleUpdate, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        raise HTTPException(status_code=404, detail="Rol no encontrado")
    if payload.permissions is not None and (
        role.name.casefold() in {"admin", "administrador"}
        or "admin" in json.loads(role.permissions)
    ):
        raise HTTPException(status_code=400, detail="Los permisos de Administrador no se pueden modificar")
    if payload.name is not None:
        role.name = payload.name.strip()
    if payload.permissions is not None:
        role.permissions = json.dumps(normalize_role_permissions(payload.permissions))
    add_audit(db, user.id, "roles.update", role.name)
    db.commit()
    return {"id": role.id, "name": role.name, "permissions": json.loads(role.permissions)}


@app.get("/api/v1/users")
def list_users(db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    return [public_user(item) for item in db.query(User).order_by(User.full_name)]


def generate_temporary_password() -> str:
    return secrets.token_urlsafe(15)


@app.post("/api/v1/users", status_code=201)
def create_user(payload: UserCreate, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    roles = db.query(Role).filter(Role.id.in_(payload.role_ids)).all()
    temporary_password = generate_temporary_password()
    item = User(
        username=payload.username.strip(),
        full_name=payload.full_name.strip(),
        email=str(payload.email).strip().lower(),
        password_hash=pwd_context.hash(temporary_password),
        must_change_password=True,
        active=payload.active,
        roles=roles,
    )
    db.add(item)
    add_audit(db, user.id, "users.create", item.username)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe un usuario con ese nombre")
    try:
        send_temporary_password(item.email, item.username, temporary_password)
    except MailerConfigurationError:
        logger.exception("SMTP is not configured while creating user %s", item.username)
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={
                "code": "email_delivery_failed",
                "message": "No se pudo enviar el correo y el usuario no se creó. Configura SMTP e inténtalo de nuevo.",
                "user_created": False,
            },
        )
    except MailDeliveryError:
        logger.exception("Email delivery failed while creating user %s", item.username)
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail={
                "code": "email_delivery_failed",
                "message": "No se pudo enviar el correo y el usuario no se creó. Revisa SMTP e inténtalo de nuevo.",
                "user_created": False,
            },
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe un usuario con ese nombre")
    return public_user(item)


@app.patch("/api/v1/users/{user_id}")
def update_user(user_id: str, payload: UserUpdate, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    item = db.query(User).filter(User.id == user_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if payload.username is not None:
        item.username = payload.username.strip()
    if payload.full_name is not None:
        item.full_name = payload.full_name.strip()
    if payload.email is not None:
        item.email = str(payload.email).strip().lower()
    if payload.role_ids is not None:
        item.roles = db.query(Role).filter(Role.id.in_(payload.role_ids)).all()
    if payload.active is not None:
        item.active = payload.active
    add_audit(db, user.id, "users.update", item.username)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe un usuario con ese nombre")
    return public_user(item)


@app.post("/api/v1/users/{user_id}/reset-password")
def reset_user_password(
    user_id: str,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_permission("admin", user)
    item = db.query(User).filter(User.id == user_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if not item.email:
        raise HTTPException(status_code=422, detail="El usuario no tiene un correo electrónico configurado")

    temporary_password = generate_temporary_password()
    item.password_hash = pwd_context.hash(temporary_password)
    item.must_change_password = True
    db.query(Session).filter(Session.user_id == item.id).delete(synchronize_session=False)
    add_audit(db, user.id, "users.password_reset", item.username)

    try:
        send_temporary_password(item.email, item.username, temporary_password)
    except MailerConfigurationError:
        logger.exception("SMTP is not configured while resetting password for user %s", item.username)
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={
                "code": "email_delivery_failed",
                "message": "No se pudo enviar el correo; la contraseña actual y las sesiones se conservaron. Configura SMTP e inténtalo de nuevo.",
                "password_reset": False,
            },
        )
    except MailDeliveryError:
        logger.exception("Email delivery failed while resetting password for user %s", item.username)
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail={
                "code": "email_delivery_failed",
                "message": "No se pudo enviar el correo; la contraseña actual y las sesiones se conservaron. Revisa SMTP e inténtalo de nuevo.",
                "password_reset": False,
            },
        )
    db.commit()
    return {"message": f"Se envió una contraseña temporal a {item.email}"}


@app.delete("/api/v1/users/{user_id}")
def deactivate_user(user_id: str, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    if user_id == user.id:
        raise HTTPException(status_code=400, detail="No puede desactivar su propia sesión")
    item = db.query(User).filter(User.id == user_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    item.active = False
    db.query(Session).filter(Session.user_id == item.id).delete()
    add_audit(db, user.id, "users.deactivate", item.username)
    db.commit()
    return public_user(item)


def validate_odoo_report(path: Path) -> dict:
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception:
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)

    if "Sheet1" not in workbook.sheetnames:
        workbook.close()
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)
    sheet = workbook["Sheet1"]
    header_rows = sheet.iter_rows(values_only=True)
    try:
        headers = next(header_rows)
    except StopIteration:
        header_rows.close()
        workbook.close()
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)
    header_rows.close()

    normalized_headers = [str(value).strip() if value is not None else "" for value in headers]
    if normalized_headers != ODOO_COLUMNS:
        workbook.close()
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)

    positions = {header: index for index, header in enumerate(normalized_headers)}
    reference_position = positions["Referencia de la orden"]
    date_position = positions["Fecha de la orden"]
    ml_sale_position = positions["Numero de Venta ML"]
    data_rows = 0
    order_references = set()
    ml_sale_numbers = set()
    missing_ml_sale_numbers = 0
    dates = []

    for row in sheet.iter_rows(min_row=2, values_only=True):
        if not any(value is not None and str(value).strip() for value in row):
            continue
        data_rows += 1
        if reference_position < len(row) and row[reference_position] is not None:
            reference = str(row[reference_position]).strip()
            if reference:
                order_references.add(reference)
        ml_sale_number = normalize_sale_number(row[ml_sale_position] if ml_sale_position < len(row) else None)
        if ml_sale_number:
            ml_sale_numbers.add(ml_sale_number)
        else:
            missing_ml_sale_numbers += 1
        if date_position < len(row) and row[date_position] is not None:
            raw_date = str(row[date_position]).strip()
            try:
                dates.append(datetime.strptime(raw_date, "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                try:
                    dates.append(datetime.fromisoformat(raw_date))
                except ValueError:
                    pass

    workbook.close()
    if not order_references:
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)

    return {
        "sheet": sheet.title,
        "row_count": data_rows,
        "order_count": len(order_references),
        "ml_sale_number_count": len(ml_sale_numbers),
        "missing_ml_sale_number_count": missing_ml_sale_numbers,
        "period_start": min(dates).isoformat() if dates else None,
        "period_end": max(dates).isoformat() if dates else None,
        "missing_columns": [],
        "unexpected_columns": [],
    }


def validate_mercado_libre_report(path: Path) -> dict:
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception:
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)

    if "Ventas MX" not in workbook.sheetnames:
        workbook.close()
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)

    sheet = workbook["Ventas MX"]
    header_rows = sheet.iter_rows(min_row=6, max_row=6, values_only=True)
    header_row = next(header_rows, None)
    header_rows.close()
    if header_row is None:
        workbook.close()
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)

    headers = [str(value).strip() if value is not None else "" for value in header_row]
    if len(headers) != 67:
        workbook.close()
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)

    def normalize(value: str) -> str:
        value = unicodedata.normalize("NFKD", value)
        value = "".join(character for character in value if not unicodedata.combining(character))
        return " ".join(value.lower().replace("#", "numero").split())

    mismatches = []
    for index, (actual, expected) in enumerate(zip(headers, MERCADO_LIBRE_COLUMNS), start=1):
        if normalize(actual) != normalize(expected):
            mismatches.append(index)

    if mismatches:
        workbook.close()
        raise HTTPException(status_code=400, detail=INVALID_FILE_STRUCTURE)

    data_rows = 0
    status_counts = {}
    status_position = headers.index("Estado")
    data_rows_iterator = sheet.iter_rows(min_row=7, values_only=True)
    for row in data_rows_iterator:
        if any(value is not None and str(value).strip() for value in row):
            data_rows += 1
            status_value = (
                str(row[status_position]).strip()
                if status_position < len(row) and row[status_position] is not None
                else ""
            )
            status_counts[status_value] = status_counts.get(status_value, 0) + 1
    data_rows_iterator.close()

    workbook.close()
    return {
        "sheet": "Ventas MX",
        "header_row": 6,
        "column_count": len(headers),
        "row_count": data_rows,
        "period_start": None,
        "period_end": None,
        "missing_columns": [],
        "unexpected_columns": [],
        "status_counts": status_counts,
    }


def read_odoo_match_rows(path: Path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook["Sheet1"]
        row_iterator = sheet.iter_rows(values_only=True)
        headers = [str(value).strip() if value is not None else "" for value in next(row_iterator)]
        row_iterator.close()
        if headers != ODOO_COLUMNS:
            raise HTTPException(
                status_code=409,
                detail="La carga de Odoo no cuenta con la estructura establecida; vuelva a subir el archivo.",
            )
        positions = {header: index for index, header in enumerate(headers)}
        sale_position = positions["Numero de Venta ML"]
        total_position = positions["Total"]
        date_position = positions["Fecha de la orden"]
        return [
            (
                row[sale_position] if sale_position < len(row) else None,
                row[total_position] if total_position < len(row) else None,
                serialize_marketplace_date(row[date_position] if date_position < len(row) else None),
            )
            for row in sheet.iter_rows(min_row=2, values_only=True)
            if any(value is not None and str(value).strip() for value in row)
        ]
    finally:
        workbook.close()


def read_mercado_libre_match_rows(path: Path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook["Ventas MX"]
        header_iterator = sheet.iter_rows(min_row=6, max_row=6, values_only=True)
        headers = [str(value).strip() if value is not None else "" for value in next(header_iterator)]
        header_iterator.close()
        positions = {header: index for index, header in enumerate(headers)}
        sale_position = positions["# de venta"]
        total_position = positions["Total (MXN)"]
        status_position = headers.index("Estado")
        units_position = headers.index("Unidades")
        sku_position = headers.index("SKU")
        title_position = headers.index("Título de la publicación")
        date_position = headers.index("Fecha de venta")
        shipment_position = headers.index("Identificador de envío")
        buyer_position = positions["Comprador"]
        suggested_price_position = headers.index(
            "Precio unitario para venta directa / Precio sugerido para reventa (MXN)"
        )

        def fill_color(cell):
            fill = getattr(cell, "fill", None)
            if fill is None:
                return None
            color = fill.fgColor
            if fill.fill_type == "solid" and color.type == "rgb":
                return color.rgb
            return None

        source_rows = []
        for excel_row, cells in enumerate(sheet.iter_rows(min_row=7), start=7):
            is_empty = not any(
                cell.value is not None and str(cell.value).strip()
                for cell in cells
            )
            source_rows.append({
                "excel_row": excel_row,
                "sale_number": cells[sale_position].value,
                "total": cells[total_position].value,
                "status_value": (
                    str(cells[status_position].value).strip()
                    if cells[status_position].value is not None
                    else ""
                ),
                "units": cells[units_position].value,
                "sku": cells[sku_position].value,
                "title": cells[title_position].value,
                "order_date": cells[date_position].value,
                "shipment_id": cells[shipment_position].value,
                "buyer": normalize_optional_text(cells[buyer_position].value),
                "suggested_unit_price": cells[suggested_price_position].value,
                "is_empty": is_empty,
                "status_fill": fill_color(cells[status_position]),
                "units_fill": fill_color(cells[50]),
            })

        result = []
        row_index = 0
        while row_index < len(source_rows):
            source_row = source_rows[row_index]
            if source_row["is_empty"]:
                row_index += 1
                continue

            sale_number = source_row["sale_number"]
            total = source_row["total"]
            status_value = source_row["status_value"]
            package_match = PACKAGE_STATUS_PATTERN.fullmatch(status_value)
            if not package_match:
                line = {
                    "sku": normalize_optional_text(source_row["sku"]),
                    "title": normalize_optional_text(source_row["title"]),
                    "units": source_row["units"],
                    "suggested_unit_price": source_row["suggested_unit_price"],
                }
                result.append((
                    sale_number,
                    total,
                    status_value,
                    0,
                    None,
                    {
                        "order_date": serialize_marketplace_date(source_row["order_date"]),
                        "shipment_id": normalize_optional_text(source_row["shipment_id"]),
                        "buyer": source_row["buyer"],
                        "reference_sku": line["sku"],
                        "order_lines": [line],
                    },
                ))
                row_index += 1
                continue

            product_count = int(package_match.group(1))
            component_rows = source_rows[row_index + 1:row_index + product_count + 1]
            if len(component_rows) != product_count:
                raise HTTPException(
                    status_code=409,
                    detail=f"El paquete de la fila {source_row['excel_row']} indica {product_count} productos, pero faltan filas de componentes.",
                )
            if (
                source_row["status_fill"] != PACKAGE_HEADER_FILL
                or source_row["units_fill"] != PACKAGE_HEADER_UNITS_FILL
                or any(
                    component["is_empty"]
                    or component["excel_row"] != source_row["excel_row"] + offset
                    or component["status_fill"] != PACKAGE_COMPONENT_FILL
                    or component["units_fill"] != PACKAGE_COMPONENT_FILL
                    for offset, component in enumerate(component_rows, start=1)
                )
            ):
                raise HTTPException(
                    status_code=409,
                    detail=f"El paquete de la fila {source_row['excel_row']} no conserva el formato esperado en sus filas de componentes.",
                )

            package_details = [
                {
                    "sku": normalize_optional_text(component["sku"]),
                    "title": normalize_optional_text(component["title"]),
                    "units": component["units"],
                    "suggested_unit_price": component["suggested_unit_price"],
                }
                for component in component_rows
            ]
            result.append((
                sale_number,
                total,
                status_value,
                product_count,
                package_details,
                {
                    "order_date": serialize_marketplace_date(source_row["order_date"]),
                    "shipment_id": normalize_optional_text(source_row["shipment_id"]),
                    "buyer": source_row["buyer"],
                    "reference_sku": normalize_optional_text(source_row["sku"]),
                    "order_lines": package_details,
                },
            ))
            row_index += product_count + 1

        return result
    finally:
        workbook.close()


def normalize_optional_text(value):
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def serialize_marketplace_date(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return normalize_optional_text(value)


def persist_status_variants(db: DbSession, batch_id: str, status_counts: dict[str, int]):
    for status_value, row_count in status_counts.items():
        rule = db.query(MercadoLibreStatusRule).filter(
            MercadoLibreStatusRule.status_value == status_value
        ).first()
        if not rule:
            rule = MercadoLibreStatusRule(status_value=status_value, action="unconfigured")
            db.add(rule)
            db.flush()
        db.add(BatchStatusVariant(batch_id=batch_id, status_value=status_value, row_count=row_count))


def sync_existing_status_variants(db: DbSession):
    batches = db.query(ImportBatch).filter(
        ImportBatch.source == "mercado_libre",
        ImportBatch.status == "validated",
    ).all()
    for batch in batches:
        has_variants = db.query(BatchStatusVariant.id).filter(
            BatchStatusVariant.batch_id == batch.id
        ).first()
        if has_variants:
            continue
        path = Path(batch.storage_path)
        if not path.is_file():
            raise HTTPException(
                status_code=409,
                detail=f"No se puede descubrir el Estado: falta el archivo cargado «{batch.filename}».",
            )
        validation = validate_mercado_libre_report(path)
        persist_status_variants(db, batch.id, validation["status_counts"])
    db.flush()


@app.get("/api/v1/batches")
def list_batches(db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_module_permission("cruce", "read", user, ("cargas.ver",))
    items = db.query(ImportBatch).order_by(ImportBatch.created_at.desc()).all()
    return [
        {
            "id": item.id,
            "source": item.source,
            "filename": item.filename,
            "fingerprint": item.fingerprint,
            "file_size": item.file_size,
            "status": item.status,
            "row_count": item.row_count,
            "period_start": item.period_start,
            "period_end": item.period_end,
            "error_message": item.error_message,
            "created_at": item.created_at.isoformat(),
        }
        for item in items
    ]


@app.get("/api/v1/configuration/marketplace-statuses")
def list_marketplace_statuses(db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_module_permission("configuracion", "read", user)
    sync_existing_status_variants(db)
    db.commit()
    rows = db.query(
        MercadoLibreStatusRule,
        func.coalesce(func.sum(BatchStatusVariant.row_count), 0),
    ).outerjoin(
        BatchStatusVariant,
        BatchStatusVariant.status_value == MercadoLibreStatusRule.status_value,
    ).group_by(
        MercadoLibreStatusRule.id,
    ).order_by(
        MercadoLibreStatusRule.status_value,
    ).all()
    return [
        {
            "id": rule.id,
            "status_value": rule.status_value,
            "action": rule.action,
            "row_count": row_count,
            "updated_at": rule.updated_at.isoformat(),
        }
        for rule, row_count in rows
    ]


@app.put("/api/v1/configuration/marketplace-statuses")
def update_marketplace_statuses(
    payload: MercadoLibreStatusRulesUpdate,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_module_permission("configuracion", "write", user)
    sync_existing_status_variants(db)
    requested_ids = [item.id for item in payload.rules]
    if len(requested_ids) != len(set(requested_ids)):
        raise HTTPException(status_code=400, detail="La configuración contiene estados duplicados")
    rules = db.query(MercadoLibreStatusRule).filter(
        MercadoLibreStatusRule.id.in_(requested_ids)
    ).all()
    if len(rules) != len(requested_ids):
        raise HTTPException(status_code=400, detail="La configuración incluye un estado que ya no existe")
    actions = {item.id: item.action for item in payload.rules}
    for rule in rules:
        rule.action = actions[rule.id]
        rule.updated_by = user.id
        rule.updated_at = datetime.utcnow()
    add_audit(db, user.id, "configuration.ml_status_rules.update", f"{len(rules)} estados")
    db.commit()
    return {"updated": len(rules)}


@app.post("/api/v1/batches/upload")
async def upload_batch(
    source: str,
    file: UploadFile = File(...),
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_module_permission("cruce", "write", user, ("cargas.subir",))
    if source not in {"mercado_libre", "odoo"}:
        raise HTTPException(status_code=400, detail="Origen no válido")
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Solo se permiten archivos Excel .xlsx")

    temp_path = UPLOAD_DIR / f".{uuid.uuid4()}.xlsx"
    size = 0
    digest = hashlib.sha256()
    try:
        with temp_path.open("wb") as target:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="El archivo excede el tamaño máximo")
                digest.update(chunk)
                target.write(chunk)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    validation = None
    try:
        if source == "odoo":
            validation = validate_odoo_report(temp_path)
        elif source == "mercado_libre":
            validation = validate_mercado_libre_report(temp_path)
    except HTTPException:
        temp_path.unlink(missing_ok=True)
        raise

    status_counts = validation.pop("status_counts", {}) if source == "mercado_libre" else {}
    if source == "mercado_libre":
        validation["status_variant_count"] = len(status_counts)
    fingerprint = digest.hexdigest()
    existing = db.query(ImportBatch).filter(
        ImportBatch.company_id == "default",
        ImportBatch.source == source,
        ImportBatch.fingerprint == fingerprint,
    ).first()
    if existing:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail="Este archivo ya fue cargado")

    final_path = UPLOAD_DIR / f"{fingerprint}.xlsx"
    shutil.move(str(temp_path), str(final_path))
    batch = ImportBatch(
        source=source,
        filename=file.filename,
        fingerprint=fingerprint,
        storage_path=str(final_path),
        file_size=size,
        status="validated" if validation else "loaded",
        row_count=validation["row_count"] if validation else None,
        period_start=validation["period_start"] if validation else None,
        period_end=validation["period_end"] if validation else None,
        uploaded_by=user.id,
    )
    db.add(batch)
    db.flush()
    if source == "mercado_libre":
        persist_status_variants(db, batch.id, status_counts)
    add_audit(db, user.id, "batches.upload", f"{source}: {file.filename}")
    db.commit()
    db.refresh(batch)
    return {
        "id": batch.id,
        "filename": batch.filename,
        "fingerprint": fingerprint,
        "status": batch.status,
        "row_count": batch.row_count,
        "period_start": batch.period_start,
        "period_end": batch.period_end,
        "validation": validation,
    }


@app.delete("/api/v1/batches/{batch_id}")
def delete_batch(batch_id: str, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_module_permission("cruce", "write", user, ("cargas.subir",))
    batch = db.query(ImportBatch).filter(ImportBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Carga no encontrada")

    used_by_run = db.query(ReconRun).filter(
        (ReconRun.ml_batch_id == batch_id) | (ReconRun.odoo_batch_id == batch_id)
    ).first()
    if used_by_run:
        raise HTTPException(status_code=409, detail="La carga ya pertenece a una corrida y no puede eliminarse")

    stored_path = Path(batch.storage_path)
    try:
        stored_path.resolve().relative_to(UPLOAD_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="La ruta almacenada no pertenece al área de cargas")

    stored_path.unlink(missing_ok=True)
    db.query(BatchStatusVariant).filter(BatchStatusVariant.batch_id == batch_id).delete()
    db.query(ImportBatch).filter(ImportBatch.id == batch_id).delete()
    add_audit(db, user.id, "batches.delete", f"{batch.source}: {batch.filename}")
    db.commit()
    return {"ok": True}


@app.get("/api/v1/runs")
def list_runs(db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_module_permission("cruce", "read", user, ("cruce.ver",))
    items = db.query(ReconRun).order_by(ReconRun.created_at.desc()).all()
    return [
        {
            "id": item.id,
            "ml_batch_id": item.ml_batch_id,
            "odoo_batch_id": item.odoo_batch_id,
            "status": item.status,
            "progress": item.progress,
            "summary": json.loads(item.summary),
            "error_message": item.error_message,
            "created_at": item.created_at.isoformat(),
        }
        for item in items
    ]


@app.delete("/api/v1/runs/{run_id}")
def delete_run(run_id: str, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_module_permission("cruce", "write", user, ("cruce.ver",))
    run = db.query(ReconRun).filter(ReconRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")

    db.query(ReconRunResult).filter(ReconRunResult.run_id == run_id).delete()
    db.delete(run)
    add_audit(db, user.id, "runs.delete", f"Corrida {run_id}")
    db.commit()
    return {"ok": True}


@app.post("/api/v1/runs", status_code=201)
def create_run(payload: dict, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_module_permission("cruce", "write", user, ("cruce.ver",))
    ml_batch_id = payload.get("ml_batch_id")
    odoo_batch_id = payload.get("odoo_batch_id")
    ml_batch = db.query(ImportBatch).filter(ImportBatch.id == ml_batch_id, ImportBatch.source == "mercado_libre").first()
    odoo_batch = db.query(ImportBatch).filter(ImportBatch.id == odoo_batch_id, ImportBatch.source == "odoo").first()
    if not ml_batch or not odoo_batch or ml_batch.status != "validated" or odoo_batch.status != "validated":
        raise HTTPException(status_code=400, detail="Seleccione una carga válida de Mercado Libre y una de Odoo")

    ml_path = Path(ml_batch.storage_path)
    odoo_path = Path(odoo_batch.storage_path)
    if not ml_path.is_file() or not odoo_path.is_file():
        raise HTTPException(status_code=409, detail="No se encontró uno de los archivos seleccionados")

    sync_existing_status_variants(db)
    status_actions = {
        rule.status_value: rule.action
        for rule in db.query(MercadoLibreStatusRule).all()
    }
    mercado_libre_rows = read_mercado_libre_match_rows(ml_path)
    try:
        ensure_statuses_configured(mercado_libre_rows, status_actions)
    except UnconfiguredStatusError:
        raise HTTPException(status_code=409, detail=UNCONFIGURED_STATUS_MESSAGE)

    odoo_rows = read_odoo_match_rows(odoo_path)
    match_rows, summary = reconcile_sales(odoo_rows, mercado_libre_rows, status_actions)
    run = ReconRun(
        ml_batch_id=ml_batch.id,
        odoo_batch_id=odoo_batch.id,
        status="completed",
        progress=100,
        summary=json.dumps(summary),
        created_by=user.id,
    )
    db.add(run)
    db.flush()
    db.add_all([
        ReconRunResult(
            run_id=run.id,
            **{
                **result,
                "package_details": (
                    json.dumps(result["package_details"], ensure_ascii=False)
                    if result.get("package_details")
                    else None
                ),
                "export_details": (
                    json.dumps(result["export_details"], ensure_ascii=False)
                    if result.get("export_details")
                    else None
                ),
            },
        )
        for result in match_rows
    ])
    add_audit(db, user.id, "runs.completed", f"ML: {ml_batch.filename}; Odoo: {odoo_batch.filename}")
    db.commit()
    db.refresh(run)
    return {
        "id": run.id,
        "ml_batch_id": run.ml_batch_id,
        "odoo_batch_id": run.odoo_batch_id,
        "status": run.status,
        "progress": run.progress,
        "summary": json.loads(run.summary),
        "created_at": run.created_at.isoformat(),
    }


@app.get("/api/v1/runs/{run_id}/results")
def list_run_results(run_id: str, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_module_permission("cruce", "read", user, ("cruce.ver",))
    run = db.query(ReconRun).filter(ReconRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    results = db.query(ReconRunResult).filter(ReconRunResult.run_id == run_id).order_by(
        ReconRunResult.category, ReconRunResult.sale_number
    ).all()
    previously_exported = find_exported_sales(
        db,
        run.company_id,
        [item.sale_number for item in results if item.category == "new" and item.sale_number],
    )

    def first_export_line(details):
        order_lines = details.get("order_lines") if isinstance(details, dict) else None
        if not isinstance(order_lines, list) or not order_lines or not isinstance(order_lines[0], dict):
            return None
        return order_lines[0]

    def read_export_details(item: ReconRunResult):
        if not item.export_details:
            return None
        try:
            return json.loads(item.export_details)
        except json.JSONDecodeError as error:
            raise HTTPException(
                status_code=409,
                detail=f"Los detalles de la venta {item.sale_number} no se pueden leer; vuelva a ejecutar el cruce.",
            ) from error

    def calculated_export_unit_price(item: ReconRunResult, details):
        if item.category != "new" or not item.export_details or item.ml_total is None:
            return None
        order_lines = details.get("order_lines") if isinstance(details, dict) else None
        if not isinstance(order_lines, list) or not order_lines:
            return None
        _, unit_prices = calculate_order_line_unit_prices(
            item.ml_total,
            order_lines,
            item.sale_number,
        )
        return float(unit_prices[0])

    def effective_exported_at(item: ReconRunResult):
        return item.exported_at or previously_exported.get(normalize_sale_number(item.sale_number))

    def serialize_result(item: ReconRunResult):
        package_details = json.loads(item.package_details) if item.package_details else None
        export_details = read_export_details(item)
        first_line = first_export_line(export_details)
        if package_details:
            first_product = next(
                (product for product in package_details if isinstance(product, dict) and product.get("sku")),
                None,
            )
            sku = first_product.get("sku") if first_product else None
            units = None
        else:
            sku = first_line.get("sku") if first_line else None
            units = first_line.get("units") if first_line else None
        exported_at = effective_exported_at(item)
        return {
            "id": item.id,
            "category": run_result_category(item),
            "sale_number": item.sale_number,
            "sale_date": normalize_result_date(
                export_details.get("order_date") if isinstance(export_details, dict) else None
            ),
            "ml_status": export_details.get("ml_status") if isinstance(export_details, dict) else None,
            "sku": sku,
            "units": units,
            "ml_total": item.ml_total,
            "odoo_total": item.odoo_total,
            "amount_difference": (
                f"{Decimal(item.ml_total) - Decimal(item.odoo_total):+.2f}"
                if run_result_category(item) == "amount_mismatch" and item.ml_total is not None and item.odoo_total is not None
                else None
            ),
            "ml_row_count": item.ml_row_count,
            "reason": item.reason,
            "package_details": package_details,
            "exported_at": exported_at.isoformat() if exported_at else None,
            "export_unit_price": calculated_export_unit_price(item, export_details),
        }

    return [serialize_result(item) for item in results]


@app.post("/api/v1/runs/{run_id}/move-to-special")
def move_run_results_to_special(
    run_id: str,
    payload: RunExportRequest,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_module_permission("cruce", "write", user, ("cruce.ver",))
    run = db.query(ReconRun).filter(ReconRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    if len(payload.result_ids) != len(set(payload.result_ids)):
        raise HTTPException(status_code=400, detail="La selección contiene registros duplicados.")

    results = []
    for start in range(0, len(payload.result_ids), EXPORT_QUERY_BATCH_SIZE):
        results.extend(
            db.query(ReconRunResult).filter(
                ReconRunResult.run_id == run_id,
                ReconRunResult.id.in_(payload.result_ids[start:start + EXPORT_QUERY_BATCH_SIZE]),
            ).with_for_update().all()
        )
    if len(results) != len(payload.result_ids):
        raise HTTPException(
            status_code=400,
            detail="Uno o más registros seleccionados no pertenecen a esta corrida.",
        )
    if any(run_result_category(item) == "special" for item in results):
        raise HTTPException(
            status_code=409,
            detail="Uno o más registros ya están en Casos especiales.",
        )
    if any(item.exported_at is not None for item in results):
        raise HTTPException(
            status_code=409,
            detail="No se pueden mover a Casos especiales registros que ya fueron exportados.",
        )

    for item in results:
        previous_reason = item.reason
        item.category = "special"
        item.reason = "Movido manualmente a Casos especiales."
        if previous_reason:
            item.reason += f" Motivo anterior: {previous_reason}"

    updated_results = db.query(ReconRunResult).filter(
        ReconRunResult.run_id == run_id,
    ).all()
    counts = {}
    for item in updated_results:
        category = run_result_category(item)
        counts[category] = counts.get(category, 0) + 1
    summary = json.loads(run.summary or "{}")
    summary.update({
        "nuevas": counts.get("new", 0),
        "coincidencias": counts.get("matched", 0),
        "sin_cambios": counts.get("matched", 0),
        "diferencias_importe": counts.get("amount_mismatch", 0),
        "odoo_sin_ml": counts.get("odoo_only", 0),
        "casos_especiales": counts.get("special", 0),
        "no_comparables": counts.get("non_comparable", 0),
        "pendientes_logisticos": counts.get("pending", 0),
    })
    run.summary = json.dumps(summary)
    add_audit(
        db,
        user.id,
        "runs.move_to_special",
        f"Corrida {run_id}: {len(results)} registros movidos a Casos especiales",
    )
    db.commit()
    return {"moved": len(results), "summary": summary}


@app.post("/api/v1/runs/{run_id}/export")
def export_run(
    run_id: str,
    payload: RunExportRequest,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_module_permission("cruce", "read", user, ("cruce.ver",))
    run = db.query(ReconRun).filter(ReconRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")

    if len(payload.result_ids) != len(set(payload.result_ids)):
        raise HTTPException(status_code=400, detail="La selección contiene registros duplicados.")
    results = load_selected_run_results(
        db,
        run_id,
        "new",
        payload.result_ids,
        lock_rows=True,
    )
    if len(results) != len(payload.result_ids):
        raise HTTPException(
            status_code=400,
            detail="Uno o más registros seleccionados no son ventas nuevas de esta corrida.",
        )
    if any(item.exported_at is not None for item in results):
        raise HTTPException(
            status_code=409,
            detail="Una o más ventas seleccionadas ya fueron exportadas y no se pueden volver a exportar.",
        )
    previously_exported = find_exported_sales(
        db,
        run.company_id,
        [item.sale_number for item in results if item.sale_number],
    )
    duplicate_sales = sorted({
        normalize_sale_number(item.sale_number)
        for item in results
        if normalize_sale_number(item.sale_number) in previously_exported
    })
    if duplicate_sales:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Las ventas {', '.join(duplicate_sales)} ya fueron exportadas en otra corrida "
                "y no se pueden volver a exportar."
            ),
        )

    output_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix="laitled-export-", suffix=".xlsx", delete=False) as output_file:
            output_path = Path(output_file.name)
        workbook = build_quotations_workbook(results, write_only=True)
        workbook.save(output_path)
        workbook.close()
        file_size = output_path.stat().st_size
        logger.info(
            "Quotation export created: run_id=%s selected=%d file=%s size=%d",
            run_id,
            len(results),
            str(output_path),
            file_size,
        )
        if file_size <= 0:
            logger.error(
                "Quotation export created an empty file: run_id=%s selected=%d",
                run_id,
                len(results),
            )

        exported_at = datetime.utcnow()
        for item in results:
            item.exported_at = exported_at
        db.add_all([
            ExportedSale(
                company_id=run.company_id,
                sale_number=normalize_sale_number(item.sale_number),
                source_run_id=run_id,
                exported_at=exported_at,
            )
            for item in results
        ])
        add_audit(
            db,
            user.id,
            "runs.export",
            f"Corrida {run_id}: {len(results)} ventas nuevas seleccionadas",
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if output_path:
            output_path.unlink(missing_ok=True)
        conflicting_sales = find_exported_sales(
            db,
            run.company_id,
            [item.sale_number for item in results if item.sale_number],
        )
        duplicate_sales = sorted({
            normalize_sale_number(item.sale_number)
            for item in results
            if normalize_sale_number(item.sale_number) in conflicting_sales
        })
        if duplicate_sales:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Las ventas {', '.join(duplicate_sales)} ya fueron exportadas en otra corrida "
                    "y no se pueden volver a exportar."
                ),
            ) from error
        raise
    except Exception:
        db.rollback()
        if output_path:
            output_path.unlink(missing_ok=True)
        raise

    return StreamingResponse(
        stream_file(output_path),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="laitled-ventas-nuevas-{run_id[:8]}.xlsx"',
            "Content-Length": str(output_path.stat().st_size),
        },
        background=BackgroundTask(output_path.unlink, missing_ok=True),
    )


@app.post("/api/v1/runs/{run_id}/export-odoo-only")
def export_odoo_only_run(
    run_id: str,
    payload: RunExportRequest,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_module_permission("cruce", "read", user, ("cruce.ver",))
    run = db.query(ReconRun).filter(ReconRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    if len(payload.result_ids) != len(set(payload.result_ids)):
        raise HTTPException(status_code=400, detail="La selección contiene registros duplicados.")

    results = load_selected_run_results(
        db,
        run_id,
        "odoo_only",
        payload.result_ids,
    )
    if len(results) != len(payload.result_ids):
        raise HTTPException(
            status_code=400,
            detail="Uno o más registros seleccionados no son ventas exclusivas de Odoo de esta corrida.",
        )

    workbook = build_odoo_only_workbook(results)
    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    add_audit(
        db,
        user.id,
        "runs.export_odoo_only",
        f"Corrida {run_id}: {len(results)} ventas exclusivas de Odoo seleccionadas",
    )
    db.commit()
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="laitled-ventas-solo-en-odoo-{run_id[:8]}.xlsx"'},
    )


@app.post("/api/v1/runs/{run_id}/export-list")
def export_run_list(
    run_id: str,
    payload: RunExportRequest,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_module_permission("cruce", "read", user, ("cruce.ver",))
    run = db.query(ReconRun).filter(ReconRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    if not payload.result_ids:
        raise HTTPException(status_code=400, detail="Seleccione al menos un registro para exportar.")
    if len(payload.result_ids) != len(set(payload.result_ids)):
        raise HTTPException(status_code=400, detail="La selección contiene registros duplicados.")

    results = []
    for start in range(0, len(payload.result_ids), EXPORT_QUERY_BATCH_SIZE):
        results.extend(
            db.query(ReconRunResult).filter(
                ReconRunResult.run_id == run_id,
                ReconRunResult.id.in_(payload.result_ids[start:start + EXPORT_QUERY_BATCH_SIZE]),
            ).all()
        )
    if len(results) != len(payload.result_ids):
        raise HTTPException(
            status_code=400,
            detail="Uno o más registros seleccionados no pertenecen a esta corrida.",
        )

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Resultados"
    sheet.append([
        "# de venta",
        "Fecha de venta",
        "SKU",
        "Unidades",
        "Estado",
        "Total ML",
        "Total Odoo",
        "Diferencia",
        "Filas ML",
        "Motivo",
    ])
    for item in results:
        export_details = json.loads(item.export_details) if item.export_details else {}
        package_details = json.loads(item.package_details) if item.package_details else None
        order_lines = export_details.get("order_lines") if isinstance(export_details, dict) else None
        first_line = order_lines[0] if isinstance(order_lines, list) and order_lines else None
        if package_details:
            first_product = next(
                (p for p in package_details if isinstance(p, dict) and p.get("sku")),
                None,
            )
            sku = first_product.get("sku") if first_product else None
            units = None
        else:
            sku = first_line.get("sku") if isinstance(first_line, dict) else None
            units = first_line.get("units") if isinstance(first_line, dict) else None
        sale_date = normalize_result_date(
            export_details.get("order_date") if isinstance(export_details, dict) else None
        )
        ml_status = export_details.get("ml_status") if isinstance(export_details, dict) else None
        diff = (
            f"{Decimal(item.ml_total) - Decimal(item.odoo_total):+.2f}"
            if item.ml_total is not None and item.odoo_total is not None
            else None
        )
        sheet.append([
            item.sale_number or "",
            sale_date or "",
            sku or "",
            units if units is not None else "",
            ml_status or "",
            item.ml_total or "",
            item.odoo_total or "",
            diff or "",
            item.ml_row_count,
            item.reason or "",
        ])

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    add_audit(
        db,
        user.id,
        "runs.export_list",
        f"Corrida {run_id}: {len(results)} registros exportados",
    )
    db.commit()
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="laitled-resultados-{run_id[:8]}.xlsx"'},
    )


def parse_quotation_date(value, sale_number):
    if value is None or not str(value).strip():
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        return value
    else:
        raw_value = str(value).strip()
        try:
            parsed = datetime.fromisoformat(raw_value.replace("Z", "+00:00"))
        except ValueError:
            try:
                return date.fromisoformat(raw_value)
            except ValueError as error:
                spanish_date = parse_spanish_quotation_date(raw_value)
                if spanish_date is not None:
                    return spanish_date
                raise HTTPException(
                    status_code=409,
                    detail=f"La fecha de venta de {sale_number} no tiene un formato válido para Odoo.",
                ) from error
    if parsed.tzinfo is not None:
        parsed = parsed.replace(tzinfo=None)
    return parsed


def normalize_result_date(value):
    if value is None or not str(value).strip():
        return None
    try:
        return parse_quotation_date(value, "de la lista").isoformat()
    except HTTPException:
        return normalize_optional_text(value)


def parse_spanish_quotation_date(value):
    match = re.fullmatch(
        r"(\d{1,2})\s+de\s+([a-záéíóúñ]+)\s+de\s+(\d{4})"
        r"(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*hs\.?)?",
        value.strip().casefold(),
    )
    if not match:
        return None

    month_number = {
        "enero": 1,
        "febrero": 2,
        "marzo": 3,
        "abril": 4,
        "mayo": 5,
        "junio": 6,
        "julio": 7,
        "agosto": 8,
        "septiembre": 9,
        "setiembre": 9,
        "octubre": 10,
        "noviembre": 11,
        "diciembre": 12,
    }.get(match.group(2))
    if month_number is None:
        return None

    try:
        return datetime(
            int(match.group(3)),
            month_number,
            int(match.group(1)),
            int(match.group(4) or 0),
            int(match.group(5) or 0),
            int(match.group(6) or 0),
        )
    except ValueError:
        return None


def parse_quotation_number(value, field_name, sale_number):
    if value is None or not str(value).strip():
        raise HTTPException(
            status_code=409,
            detail=f"La venta {sale_number} no tiene un valor válido en {field_name}.",
        )
    try:
        number = Decimal(str(value).strip().replace("$", "").replace(",", ""))
    except InvalidOperation as error:
        raise HTTPException(
            status_code=409,
            detail=f"La venta {sale_number} no tiene un valor numérico válido en {field_name}.",
        ) from error
    if not number.is_finite():
        raise HTTPException(
            status_code=409,
            detail=f"La venta {sale_number} no tiene un valor numérico válido en {field_name}.",
        )
    return number


def allocate_total_by_quantity(total, quantities):
    total_cents = (total * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    total_quantity = sum(quantities, Decimal("0"))
    exact_line_cents = [
        total_cents * quantity / total_quantity
        for quantity in quantities
    ]
    allocated_line_cents = [
        amount.to_integral_value(rounding=ROUND_FLOOR)
        for amount in exact_line_cents
    ]
    remaining_cents = int(total_cents - sum(allocated_line_cents, Decimal("0")))
    remainder_order = sorted(
        range(len(quantities)),
        key=lambda index: exact_line_cents[index] - allocated_line_cents[index],
        reverse=True,
    )
    for index in remainder_order[:remaining_cents]:
        allocated_line_cents[index] += 1
    return [
        amount_cents / Decimal("100") / quantity
        for amount_cents, quantity in zip(allocated_line_cents, quantities)
    ]


def calculate_order_line_unit_prices(total_value, order_lines, sale_number):
    total_paid = parse_quotation_number(total_value, "Total (MXN)", sale_number)
    quantities = []
    for line in order_lines:
        if not isinstance(line, dict):
            raise HTTPException(
                status_code=409,
                detail=f"La venta {sale_number} tiene una línea de producto con datos inválidos.",
            )
        quantity = parse_quotation_number(
            line.get("units"),
            "Order Lines/Quantity",
            sale_number,
        )
        if quantity <= 0:
            raise HTTPException(
                status_code=409,
                detail=f"La venta {sale_number} tiene una cantidad de producto no válida; debe ser mayor que cero.",
            )
        quantities.append(quantity)
    return quantities, allocate_total_by_quantity(total_paid, quantities)


def build_odoo_only_workbook(results):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Ventas solo en Odoo"
    sheet.append(["Número de venta", "Total Odoo", "Detalle"])
    for item in results:
        sheet.append([
            normalize_optional_text(item.sale_number),
            item.odoo_total,
            item.reason,
        ])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        max_length = max(len(str(cell.value)) if cell.value is not None else 0 for cell in column)
        column_letter = column[0].column_letter
        sheet.column_dimensions[column_letter].width = min(max(max_length + 2, 12), 80)
    return workbook


def build_quotations_workbook(results, write_only=False):
    workbook = Workbook(write_only=write_only)
    if write_only:
        sheet = workbook.create_sheet(title="Quotations")
    else:
        sheet = workbook.active
        sheet.title = "Quotations"
    sheet.append(QUOTATION_COLUMNS)
    for item in results:
        sale_number = normalize_optional_text(item.sale_number)
        if not sale_number:
            raise HTTPException(
                status_code=409,
                detail="No se puede exportar una venta nueva sin su número de Mercado Libre.",
            )
        if not item.export_details:
            raise HTTPException(
                status_code=409,
                detail=f"No hay detalle de productos para la venta {sale_number}; vuelva a ejecutar el cruce con el archivo de Mercado Libre.",
            )
        try:
            details = json.loads(item.export_details)
        except json.JSONDecodeError as error:
            raise HTTPException(
                status_code=409,
                detail=f"Los detalles de la venta {sale_number} no se pueden leer; vuelva a ejecutar el cruce.",
            ) from error
        order_lines = details.get("order_lines") if isinstance(details, dict) else None
        if not isinstance(order_lines, list) or not order_lines:
            raise HTTPException(
                status_code=409,
                detail=f"La venta {sale_number} no tiene líneas de producto para importar en Odoo.",
            )

        reference_sku = normalize_optional_text(details.get("reference_sku"))
        shipment_id = normalize_optional_text(details.get("shipment_id"))
        if shipment_id:
            customer_reference = f"{reference_sku or ''} / {shipment_id}"
        else:
            customer_reference = reference_sku or ""
        buyer = normalize_optional_text(details.get("buyer"))
        order_date = parse_quotation_date(details.get("order_date"), sale_number)
        quantities, unit_prices = calculate_order_line_unit_prices(
            item.ml_total,
            order_lines,
            sale_number,
        )
        for line_index, (line, quantity, unit_price) in enumerate(zip(order_lines, quantities, unit_prices)):
            sku = normalize_optional_text(line.get("sku"))
            if not sku:
                raise HTTPException(
                    status_code=409,
                    detail=f"La venta {sale_number} tiene una línea sin SKU; no puede importarse como producto en Odoo.",
                )
            values = [""] * len(QUOTATION_COLUMNS)
            if line_index == 0:
                values[0] = "MERCADO LIBRE P. EN GRAL."
                values[1] = order_date or ""
                values[8] = "Sitio web"
                values[9] = "Isaac Garcia Rivera"
                values[10] = "ML Full"
                values[11] = "Gastos en general"
                values[12] = "MercadoLibre"
                values[13] = customer_reference
                values[14] = buyer or ""
                values[16] = sale_number
            values[4] = sku
            values[5] = float(quantity)
            values[6] = float(unit_price)
            if line_index == 0 and order_date is not None and write_only:
                date_cell = WriteOnlyCell(sheet, value=order_date)
                date_cell.number_format = (
                    "yyyy-mm-dd hh:mm:ss.000"
                    if isinstance(order_date, datetime)
                    else "yyyy-mm-dd"
                )
                values[1] = date_cell
            sheet.append(values)
            if line_index == 0 and order_date is not None and not write_only:
                date_cell = sheet.cell(row=sheet.max_row, column=2)
                date_cell.number_format = (
                    "yyyy-mm-dd hh:mm:ss.000"
                    if isinstance(order_date, datetime)
                    else "yyyy-mm-dd"
                )
    return workbook


def stream_file(path: Path, chunk_size=1024 * 1024):
    stream_size = 0
    try:
        with path.open("rb") as source:
            while True:
                chunk = source.read(chunk_size)
                if not chunk:
                    break
                stream_size += len(chunk)
                yield chunk
        logger.info("Quotation export stream finished: file=%s size=%d", str(path), stream_size)
    finally:
        path.unlink(missing_ok=True)


@app.get("/api/v1/audit")
def list_audit(db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    items = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(200).all()
    return [{"id": item.id, "user_id": item.user_id, "action": item.action, "detail": item.detail, "created_at": item.created_at.isoformat()} for item in items]


def _reference_permission_set(user: User) -> set[str]:
    return set(permissions(user.roles))


def _is_reference_admin(user: User) -> bool:
    role_names = {role.name.casefold() for role in user.roles}
    return "admin" in role_names or "administrador" in role_names or "admin" in _reference_permission_set(user)


def _require_reference_access(user: User, *required_permissions: str):
    if _is_reference_admin(user):
        return
    available = _reference_permission_set(user)
    if not has_module_permission(user, "referencias", "read") and not any(
        permission in available for permission in required_permissions
    ):
        raise HTTPException(status_code=403, detail="No tiene permiso para consultar el módulo Referencias")


def _reference_is_warehouse(user: User) -> bool:
    return "referencias.ver_operacion" in _reference_permission_set(user) and not _is_reference_admin(user)


def _reference_has_full_access(user: User) -> bool:
    return (
        _is_reference_admin(user)
        or "referencias.ver_todas" in _reference_permission_set(user)
        or has_module_permission(user, "referencias", "read")
    )


def _reference_warehouse_only_for(reference: ShippingReference, user: User) -> bool:
    if not _reference_is_warehouse(user) or _reference_has_full_access(user):
        return False
    available = _reference_permission_set(user)
    return not ("referencias.ver_propias" in available and reference.seller_id == user.id)


def _reference_address_complete(reference: ShippingReference) -> bool:
    required = (
        reference.postal_code,
        reference.street,
        reference.exterior_number,
        reference.neighborhood,
        reference.municipality,
        reference.state,
    )
    return all(value and value.strip() for value in required)


def _reference_payload(reference: ShippingReference, warehouse_view: bool = False) -> dict:
    return {
        "id": reference.id,
        "reference_code": reference.reference_code,
        "origin": reference.origin,
        "sale_number": reference.sale_number,
        "quote_number": None if warehouse_view else reference.quote_number,
        "amount": None if warehouse_view else str(reference.amount),
        "currency": reference.currency,
        "postal_code": reference.postal_code,
        "street": reference.street,
        "exterior_number": reference.exterior_number,
        "interior_number": reference.interior_number,
        "neighborhood": reference.neighborhood,
        "municipality": reference.municipality,
        "state": reference.state,
        "address_references": reference.address_references,
        "customer_name": reference.customer_name,
        "seller_id": None if warehouse_view else reference.seller_id,
        "seller_name": None if warehouse_view else reference.seller.full_name,
        "status": reference.status,
        "paid_at": reference.paid_at.isoformat() if reference.paid_at else None,
        "carrier": reference.carrier,
        "tracking_number": reference.tracking_number,
        "packed_at": reference.packed_at.isoformat() if reference.packed_at else None,
        "shipped_at": reference.shipped_at.isoformat() if reference.shipped_at else None,
        "cancellation_reason": None if warehouse_view else reference.cancellation_reason,
        "created_at": reference.created_at.isoformat(),
        "updated_at": reference.updated_at.isoformat(),
    }


def _record_reference_change(
    db: DbSession,
    reference: ShippingReference,
    user: User,
    action: str,
    detail: dict | str = "",
    previous_status: str | None = None,
    new_status: str | None = None,
):
    serialized_detail = json.dumps(detail, ensure_ascii=False, default=str) if isinstance(detail, dict) else detail
    db.add(
        ReferenceChange(
            reference_id=reference.id,
            user_id=user.id,
            action=action,
            previous_status=previous_status,
            new_status=new_status,
            detail=serialized_detail,
        )
    )
    add_audit(db, user.id, f"referencias.{action.lower()}", f"{reference.reference_code}: {serialized_detail}")


def _next_reference_code(db: DbSession, origin: str, year: int) -> str:
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        db.execute(
            sqlite_insert(ReferenceCounter)
            .values(year=year, value=0)
            .on_conflict_do_nothing(index_elements=[ReferenceCounter.year])
        )
    elif dialect == "postgresql":
        db.execute(
            postgresql_insert(ReferenceCounter)
            .values(year=year, value=0)
            .on_conflict_do_nothing(index_elements=[ReferenceCounter.year])
        )
    else:
        counter = db.query(ReferenceCounter).filter(ReferenceCounter.year == year).with_for_update().first()
        if not counter:
            counter = ReferenceCounter(year=year, value=0)
            db.add(counter)
            db.flush()

    next_value = db.execute(
        update(ReferenceCounter)
        .where(ReferenceCounter.year == year)
        .values(value=ReferenceCounter.value + 1)
        .returning(ReferenceCounter.value)
    ).scalar_one()
    return f"LTL-{REFERENCE_ORIGINS[origin]}-{year}-{next_value:06d}"


def _get_reference_or_404(db: DbSession, reference_id: str) -> ShippingReference:
    reference = db.query(ShippingReference).filter(ShippingReference.id == reference_id).first()
    if not reference:
        raise HTTPException(status_code=404, detail="Referencia no encontrada")
    return reference


def _require_reference_visibility(reference: ShippingReference, user: User):
    if _reference_has_full_access(user):
        return
    available = _reference_permission_set(user)
    if _reference_is_warehouse(user):
        operational_status = reference.status in {"PAGADO", "EN_PROCESO_EMBALAJE", "ENVIADO", "CANCELADO"}
        own_reference = "referencias.ver_propias" in available and reference.seller_id == user.id
        historical_reference = "referencias.historico" in available and reference.status in {"ENVIADO", "CANCELADO"}
        if operational_status or own_reference or historical_reference:
            return
        raise HTTPException(status_code=404, detail="Referencia no encontrada")
    if "referencias.ver_propias" in available and reference.seller_id == user.id:
        return
    if "referencias.historico" in available and reference.status in {"ENVIADO", "CANCELADO"}:
        return
    raise HTTPException(status_code=404, detail="Referencia no encontrada")


def _reference_catalog(db: DbSession) -> dict:
    values = {item.key: json.loads(item.value) for item in db.query(ReferenceCatalog).all()}
    catalog = {**DEFAULT_REFERENCE_CATALOG, **values}
    catalog["origins"] = [origin for origin in catalog["origins"] if origin in REFERENCE_ORIGINS]
    return catalog


@app.get("/api/v1/references/catalog")
def get_reference_catalog(db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    _require_reference_access(
        user,
        "referencias.ver_propias",
        "referencias.ver_todas",
        "referencias.ver_operacion",
        "referencias.historico",
    )
    catalog = _reference_catalog(db)
    allowed_catalog_roles = {"referencias.ticket_propio", "referencias.comprobantes"}
    if not (_is_reference_admin(user) or allowed_catalog_roles & _reference_permission_set(user)):
        catalog.update({"bank_name": "", "account_number": "", "clabe": "", "account_holder": ""})
    return catalog


@app.put("/api/v1/references/catalog")
def update_reference_catalog(
    payload: ReferenceCatalogUpdate,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_permission("admin", user)
    data = payload.model_dump()
    data["origins"] = list(dict.fromkeys(data["origins"]))
    data["carriers"] = list(dict.fromkeys(value.strip() for value in data["carriers"] if value.strip()))
    data["cancellation_reasons"] = list(dict.fromkeys(value.strip() for value in data["cancellation_reasons"] if value.strip()))
    if not data["carriers"] or not data["cancellation_reasons"]:
        raise HTTPException(status_code=422, detail="Configura al menos una paquetería y un motivo de cancelación")
    if data["clabe"] and (len(data["clabe"]) != 18 or not data["clabe"].isdigit()):
        raise HTTPException(status_code=422, detail="La CLABE debe tener exactamente 18 dígitos")
    for key, value in data.items():
        setting = db.query(ReferenceCatalog).filter(ReferenceCatalog.key == key).first()
        if not setting:
            setting = ReferenceCatalog(key=key, value=json.dumps(value, ensure_ascii=False), updated_by=user.id)
            db.add(setting)
        else:
            setting.value = json.dumps(value, ensure_ascii=False)
            setting.updated_by = user.id
            setting.updated_at = datetime.utcnow()
    add_audit(db, user.id, "referencias.catalogo.actualizado", "Catálogos y datos bancarios actualizados")
    db.commit()
    return _reference_catalog(db)


@app.get("/api/v1/references")
def list_references(
    status: str | None = None,
    origin: str | None = None,
    search: str | None = None,
    seller_id: str | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    limit: int = 100,
    offset: int = 0,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    _require_reference_access(
        user,
        "referencias.ver_propias",
        "referencias.ver_todas",
        "referencias.ver_operacion",
        "referencias.historico",
    )
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="El rango de fechas no es válido")
    query = db.query(ShippingReference)
    if _reference_is_warehouse(user) and not _reference_has_full_access(user):
        operational_scope = ShippingReference.status.in_(["PAGADO", "EN_PROCESO_EMBALAJE", "ENVIADO", "CANCELADO"])
        scopes = [operational_scope]
        if "referencias.ver_propias" in _reference_permission_set(user):
            scopes.append(ShippingReference.seller_id == user.id)
        query = query.filter(or_(*scopes))
    elif seller_id and _is_reference_admin(user):
        query = query.filter(ShippingReference.seller_id == seller_id)
    elif not _reference_has_full_access(user):
        scopes = []
        if "referencias.ver_propias" in _reference_permission_set(user):
            scopes.append(ShippingReference.seller_id == user.id)
        if "referencias.historico" in _reference_permission_set(user):
            scopes.append(ShippingReference.status.in_(["ENVIADO", "CANCELADO"]))
        if scopes:
            query = query.filter(or_(*scopes))
    if status:
        statuses = [value.strip() for value in status.split(",") if value.strip()]
        if not statuses or any(value not in REFERENCE_STATUSES for value in statuses):
            raise HTTPException(status_code=422, detail="Estado de referencia inválido")
        if (
            _reference_is_warehouse(user)
            and not _reference_has_full_access(user)
            and "referencias.ver_propias" not in _reference_permission_set(user)
            and "PENDIENTE" in statuses
        ):
            raise HTTPException(status_code=403, detail="Almacén no tiene acceso a referencias pendientes")
        query = query.filter(ShippingReference.status.in_(statuses))
    if origin:
        if origin not in REFERENCE_ORIGINS:
            raise HTTPException(status_code=422, detail="Origen inválido")
        query = query.filter(ShippingReference.origin == origin)
    if search and search.strip():
        term = f"%{search.strip()}%"
        search_filters = [
            ShippingReference.reference_code.ilike(term),
            ShippingReference.sale_number.ilike(term),
        ]
        if not _reference_is_warehouse(user) or _reference_has_full_access(user):
            query = query.join(User, User.id == ShippingReference.seller_id)
            search_filters.extend([
                ShippingReference.quote_number.ilike(term),
                User.full_name.ilike(term),
                cast(ShippingReference.amount, String).ilike(term),
            ])
        query = query.filter(or_(*search_filters))
    if created_from:
        query = query.filter(ShippingReference.created_at >= datetime.combine(created_from, datetime.min.time()))
    if created_to:
        query = query.filter(ShippingReference.created_at < datetime.combine(created_to + timedelta(days=1), datetime.min.time()))
    total = query.count()
    items = query.order_by(ShippingReference.created_at.desc()).offset(max(offset, 0)).limit(min(max(limit, 1), 200)).all()
    return {
        "items": [_reference_payload(item, _reference_warehouse_only_for(item, user)) for item in items],
        "total": total,
    }


@app.post("/api/v1/references", status_code=201)
def create_reference(
    payload: ReferenceCreate,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_permission("referencias.crear", user)
    is_admin = _is_reference_admin(user)
    if not is_admin and payload.seller_id and payload.seller_id != user.id:
        raise HTTPException(status_code=403, detail="No puede asignar una referencia a otro vendedor")
    seller_id = payload.seller_id if is_admin and payload.seller_id else user.id
    seller = db.query(User).filter(User.id == seller_id, User.active.is_(True)).first()
    if not seller:
        raise HTTPException(status_code=422, detail="Selecciona un vendedor activo")
    if "referencias.ver_propias" not in _reference_permission_set(seller):
        raise HTTPException(status_code=422, detail="El usuario seleccionado no tiene el rol Vendedor")
    values = payload.model_dump(exclude={"seller_id"})
    values = {key: value.strip() if isinstance(value, str) else value for key, value in values.items()}
    if not values["sale_number"] or not values["quote_number"]:
        raise HTTPException(status_code=422, detail="Número de venta y cotización son obligatorios")
    if payload.origin not in _reference_catalog(db)["origins"]:
        raise HTTPException(status_code=422, detail="El origen seleccionado está inactivo")
    duplicate = (
        db.query(ShippingReference)
        .filter(
            ShippingReference.origin == payload.origin,
            ShippingReference.sale_number == values["sale_number"],
            ShippingReference.status.notin_(["ENVIADO", "CANCELADO"]),
        )
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=409, detail="Ya existe una referencia activa para esta venta")
    reference = ShippingReference(
        **values,
        reference_code=_next_reference_code(db, payload.origin, datetime.utcnow().year),
        seller_id=seller_id,
        created_by=user.id,
    )
    try:
        db.add(reference)
        db.flush()
        _record_reference_change(
            db,
            reference,
            user,
            "CREADO",
            {"origen": reference.origin, "numero_venta": reference.sale_number},
            new_status=reference.status,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        duplicate = (
            db.query(ShippingReference)
            .filter(
                ShippingReference.origin == payload.origin,
                ShippingReference.sale_number == payload.sale_number.strip(),
                ShippingReference.status.notin_(["ENVIADO", "CANCELADO"]),
            )
            .first()
        )
        if duplicate:
            raise HTTPException(status_code=409, detail="Ya existe una referencia activa para esta venta")
        raise
    db.refresh(reference)
    return _reference_payload(reference)


@app.get("/api/v1/references/{reference_id}")
def get_reference(
    reference_id: str,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    reference = _get_reference_or_404(db, reference_id)
    _require_reference_visibility(reference, user)
    warehouse_view = _reference_warehouse_only_for(reference, user)
    changes = (
        db.query(ReferenceChange, User.full_name)
        .join(User, User.id == ReferenceChange.user_id)
        .filter(ReferenceChange.reference_id == reference.id)
        .order_by(ReferenceChange.created_at.asc())
        .all()
    )
    if warehouse_view:
        changes = [row for row in changes if row[0].action in {"INICIADO_EMBALAJE", "MARCADO_ENVIADO"}]
    return {
        **_reference_payload(reference, warehouse_view),
        "changes": [
            {
                "id": change.id,
                "action": change.action,
                "previous_status": change.previous_status,
                "new_status": change.new_status,
                "detail": "" if warehouse_view else change.detail,
                "user_name": "" if warehouse_view else full_name,
                "created_at": change.created_at.isoformat(),
            }
            for change, full_name in changes
        ],
        "proofs": (
            []
            if warehouse_view or not ({"referencias.comprobantes"} & _reference_permission_set(user)) and not _is_reference_admin(user)
            else [
                {
                    "id": proof.id,
                    "original_name": proof.original_name,
                    "created_at": proof.created_at.isoformat(),
                    "created_by": proof.created_by,
                }
                for proof in db.query(ReferencePaymentProof)
                .filter(ReferencePaymentProof.reference_id == reference.id)
                .order_by(ReferencePaymentProof.created_at.desc())
            ]
        ),
    }


@app.patch("/api/v1/references/{reference_id}")
def update_reference(
    reference_id: str,
    payload: ReferenceUpdate,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    reference = _get_reference_or_404(db, reference_id)
    is_admin = _is_reference_admin(user)
    if not is_admin:
        require_permission("referencias.editar_propia", user)
        if reference.seller_id != user.id:
            raise HTTPException(status_code=404, detail="Referencia no encontrada")
    if reference.status != "PENDIENTE":
        raise HTTPException(status_code=409, detail="Solo se pueden editar referencias pendientes")
    changes = payload.model_dump(exclude_unset=True)
    changes.pop("seller_id", None)
    if not changes:
        raise HTTPException(status_code=422, detail="No hay cambios para guardar")
    normalized_changes = {key: value.strip() if isinstance(value, str) else value for key, value in changes.items()}
    for required_field in ("origin", "sale_number", "quote_number", "amount"):
        if required_field in normalized_changes and normalized_changes[required_field] is None:
            raise HTTPException(status_code=422, detail=f"El campo {required_field} no puede quedar vacío")
    if "origin" in normalized_changes and normalized_changes["origin"] not in _reference_catalog(db)["origins"]:
        raise HTTPException(status_code=422, detail="El origen seleccionado está inactivo")
    next_origin = normalized_changes.get("origin", reference.origin)
    next_sale_number = normalized_changes.get("sale_number", reference.sale_number)
    duplicate = (
        db.query(ShippingReference)
        .filter(
            ShippingReference.id != reference.id,
            ShippingReference.origin == next_origin,
            ShippingReference.sale_number == next_sale_number,
            ShippingReference.status.notin_(["ENVIADO", "CANCELADO"]),
        )
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=409, detail="Ya existe una referencia activa para esta venta")
    old_status = reference.status
    for key, value in normalized_changes.items():
        setattr(reference, key, value)
    _record_reference_change(db, reference, user, "EDITADO", normalized_changes, old_status, reference.status)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe una referencia activa para esta venta")
    db.refresh(reference)
    return _reference_payload(reference)


@app.post("/api/v1/references/{reference_id}/pay")
def mark_reference_paid(
    reference_id: str,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_permission("referencias.confirmar_pago", user)
    reference = _get_reference_or_404(db, reference_id)
    if reference.status != "PENDIENTE":
        raise HTTPException(status_code=409, detail="Solo una referencia pendiente puede marcarse como pagada")
    if not _reference_address_complete(reference):
        raise HTTPException(status_code=422, detail="Completa la dirección y el código postal antes de confirmar el pago")
    previous_status = reference.status
    reference.status = "PAGADO"
    reference.paid_at = datetime.utcnow()
    _record_reference_change(db, reference, user, "MARCADO_PAGADO", previous_status=previous_status, new_status=reference.status)
    db.commit()
    return _reference_payload(reference)


@app.post("/api/v1/references/{reference_id}/packing")
def start_reference_packing(
    reference_id: str,
    payload: ReferencePacking,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_permission("referencias.iniciar_embalaje", user)
    reference = _get_reference_or_404(db, reference_id)
    if reference.status != "PAGADO":
        raise HTTPException(status_code=409, detail="Solo se puede iniciar el embalaje de una referencia PAGADA")
    catalog = _reference_catalog(db)
    if payload.carrier.strip() not in catalog["carriers"]:
        raise HTTPException(status_code=422, detail="Selecciona una paquetería configurada")
    if not payload.tracking_number.strip():
        raise HTTPException(status_code=422, detail="El número de guía es obligatorio")
    previous_status = reference.status
    reference.status = "EN_PROCESO_EMBALAJE"
    reference.carrier = payload.carrier.strip()
    reference.tracking_number = payload.tracking_number.strip()
    reference.packed_at = datetime.utcnow()
    _record_reference_change(
        db,
        reference,
        user,
        "INICIADO_EMBALAJE",
        {"paqueteria": reference.carrier, "guia": reference.tracking_number},
        previous_status,
        reference.status,
    )
    db.commit()
    return _reference_payload(reference)


@app.post("/api/v1/references/{reference_id}/ship")
def ship_reference(
    reference_id: str,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_permission("referencias.confirmar_envio", user)
    reference = _get_reference_or_404(db, reference_id)
    if reference.status != "EN_PROCESO_EMBALAJE" or not reference.tracking_number:
        raise HTTPException(status_code=409, detail="La referencia debe estar en embalaje y tener guía antes del envío")
    previous_status = reference.status
    reference.status = "ENVIADO"
    reference.shipped_at = datetime.utcnow()
    _record_reference_change(db, reference, user, "MARCADO_ENVIADO", previous_status=previous_status, new_status=reference.status)
    db.commit()
    return _reference_payload(reference)


@app.post("/api/v1/references/{reference_id}/cancel")
def cancel_reference(
    reference_id: str,
    payload: ReferenceReason,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    reference = _get_reference_or_404(db, reference_id)
    is_admin = _is_reference_admin(user)
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="El motivo de cancelación es obligatorio")
    if is_admin:
        if reference.status in {"ENVIADO", "CANCELADO"}:
            raise HTTPException(status_code=409, detail="El registro cerrado requiere una corrección administrativa")
    else:
        require_permission("referencias.cancelar_propia", user)
        if reference.seller_id != user.id:
            raise HTTPException(status_code=404, detail="Referencia no encontrada")
        if reference.status != "PENDIENTE":
            raise HTTPException(status_code=403, detail="Solo se pueden cancelar referencias propias pendientes")
    previous_status = reference.status
    reference.status = "CANCELADO"
    reference.cancellation_reason = reason
    _record_reference_change(
        db,
        reference,
        user,
        "CANCELADO",
        {"motivo": reference.cancellation_reason},
        previous_status,
        reference.status,
    )
    db.commit()
    return _reference_payload(reference)


@app.post("/api/v1/references/{reference_id}/correction")
def correct_reference_status(
    reference_id: str,
    payload: ReferenceCorrection,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_permission("admin", user)
    reference = _get_reference_or_404(db, reference_id)
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="El motivo de corrección es obligatorio")
    if payload.status == reference.status:
        raise HTTPException(status_code=422, detail="El estado seleccionado ya está aplicado")
    previous_status = reference.status
    reference.status = payload.status
    if payload.status == "PAGADO" and not reference.paid_at:
        reference.paid_at = datetime.utcnow()
    if payload.status == "EN_PROCESO_EMBALAJE":
        if not reference.carrier or not reference.tracking_number:
            raise HTTPException(status_code=422, detail="Captura paquetería y guía antes de corregir a embalaje")
        reference.packed_at = reference.packed_at or datetime.utcnow()
    if payload.status == "ENVIADO":
        if not reference.carrier or not reference.tracking_number:
            raise HTTPException(status_code=422, detail="Captura paquetería y guía antes de corregir a Enviado")
        reference.shipped_at = reference.shipped_at or datetime.utcnow()
    if payload.status == "CANCELADO":
        reference.cancellation_reason = reason
    _record_reference_change(
        db,
        reference,
        user,
        "CORRECCION_ADMIN",
        {"motivo": reason},
        previous_status,
        reference.status,
    )
    db.commit()
    return _reference_payload(reference)


@app.post("/api/v1/references/{reference_id}/proofs", status_code=201)
async def upload_reference_proof(
    reference_id: str,
    file: UploadFile = File(...),
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_permission("referencias.comprobantes", user)
    reference = _get_reference_or_404(db, reference_id)
    content = await file.read(MAX_REFERENCE_PROOF_BYTES + 1)
    if not content or len(content) > MAX_REFERENCE_PROOF_BYTES:
        raise HTTPException(status_code=413, detail="El comprobante debe tener un tamaño máximo de 5 MB")
    extension = Path(file.filename or "").suffix.lower()
    signatures = {
        ".pdf": (b"%PDF-", "application/pdf"),
        ".png": (b"\x89PNG\r\n\x1a\n", "image/png"),
        ".jpg": (b"\xff\xd8\xff", "image/jpeg"),
        ".jpeg": (b"\xff\xd8\xff", "image/jpeg"),
    }
    if extension not in signatures or not content.startswith(signatures[extension][0]):
        raise HTTPException(status_code=415, detail="Solo se permiten comprobantes PDF, JPG o PNG válidos")
    REFERENCE_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    proof_id = str(uuid.uuid4())
    stored_path = REFERENCE_UPLOAD_DIR / f"{proof_id}{extension}"
    stored_path.write_bytes(content)
    proof = ReferencePaymentProof(
        id=proof_id,
        reference_id=reference.id,
        stored_path=str(stored_path.resolve()),
        original_name=Path(file.filename or f"comprobante{extension}").name[:255],
        content_type=signatures[extension][1],
        file_size=len(content),
        created_by=user.id,
    )
    db.add(proof)
    _record_reference_change(db, reference, user, "COMPROBANTE_AGREGADO", {"nombre": proof.original_name})
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        stored_path.unlink(missing_ok=True)
        raise
    return {"id": proof.id, "original_name": proof.original_name, "created_at": proof.created_at.isoformat()}


@app.get("/api/v1/references/{reference_id}/proofs/{proof_id}")
def download_reference_proof(
    reference_id: str,
    proof_id: str,
    db: DbSession = Depends(get_db),
    user: User = Depends(require_user),
):
    require_permission("referencias.comprobantes", user)
    proof = (
        db.query(ReferencePaymentProof)
        .filter(
            ReferencePaymentProof.id == proof_id,
            ReferencePaymentProof.reference_id == reference_id,
        )
        .first()
    )
    if not proof:
        raise HTTPException(status_code=404, detail="Comprobante no encontrado")
    path = Path(proof.stored_path).resolve()
    if not path.is_relative_to(REFERENCE_UPLOAD_DIR.resolve()) or not path.is_file():
        raise HTTPException(status_code=404, detail="El archivo del comprobante no está disponible")
    return FileResponse(path, media_type=proof.content_type, filename=proof.original_name)
