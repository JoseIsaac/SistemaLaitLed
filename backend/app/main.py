import hashlib
import io
import json
import os
import shutil
import uuid
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from passlib.context import CryptContext
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from .database import Base, SessionLocal, engine, get_db
from .models import (
    AuditLog,
    BatchStatusVariant,
    ImportBatch,
    MercadoLibreStatusRule,
    ReconRun,
    ReconRunResult,
    Role,
    Session,
    User,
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
    RoleCreate,
    RoleUpdate,
    UserCreate,
    UserUpdate,
)


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "./uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))

ODOO_COLUMNS = [
    "Referencia de la orden",
    "Fecha de la orden",
    "Cliente",
    "Numero de Venta ML",
    "Total",
    "Estado",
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
        "active": user.active,
        "roles": [{"id": role.id, "name": role.name} for role in user.roles],
        "permissions": permissions(user.roles),
    }


def add_audit(db: DbSession, user_id: str | None, action: str, detail: str = ""):
    db.add(AuditLog(user_id=user_id, action=action, detail=detail))


def require_user(authorization: str = Header(default="", alias="Authorization"), db: DbSession = Depends(get_db)):
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Sesión requerida")
    token = authorization.removeprefix("Bearer ").strip()
    session = db.query(Session).filter(Session.id == token).first()
    if not session or session.expires_at < datetime.utcnow():
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")
    user = db.query(User).filter(User.id == session.user_id).first()
    if not user or not user.active:
        raise HTTPException(status_code=401, detail="Usuario inactivo")
    return user


def require_permission(permission: str, user: User):
    role_names = {role.name.lower() for role in user.roles}
    is_admin = "admin" in role_names or "administrador" in role_names or "admin" in permissions(user.roles)
    if not is_admin and permission not in permissions(user.roles):
        raise HTTPException(status_code=403, detail="No tiene permiso para realizar esta acción")


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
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
        admin = db.query(User).filter(User.username == "admin").first()
        if not admin:
            admin = User(
                username="admin",
                full_name="Administrador",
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


@app.post("/api/v1/roles", status_code=201)
def create_role(payload: RoleCreate, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    role = Role(name=payload.name.strip(), permissions=json.dumps(payload.permissions))
    db.add(role)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe un rol con ese nombre")
    add_audit(db, user.id, "roles.create", role.name)
    db.commit()
    return {"id": role.id, "name": role.name, "permissions": payload.permissions}


@app.patch("/api/v1/roles/{role_id}")
def update_role(role_id: str, payload: RoleUpdate, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        raise HTTPException(status_code=404, detail="Rol no encontrado")
    if payload.name is not None:
        role.name = payload.name.strip()
    if payload.permissions is not None:
        role.permissions = json.dumps(payload.permissions)
    add_audit(db, user.id, "roles.update", role.name)
    db.commit()
    return {"id": role.id, "name": role.name, "permissions": json.loads(role.permissions)}


@app.get("/api/v1/users")
def list_users(db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    return [public_user(item) for item in db.query(User).order_by(User.full_name)]


@app.post("/api/v1/users", status_code=201)
def create_user(payload: UserCreate, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    roles = db.query(Role).filter(Role.id.in_(payload.role_ids)).all()
    item = User(
        username=payload.username.strip(),
        full_name=payload.full_name.strip(),
        password_hash=pwd_context.hash(payload.password),
        active=payload.active,
        roles=roles,
    )
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe un usuario con ese nombre")
    add_audit(db, user.id, "users.create", item.username)
    db.commit()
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
    if payload.password:
        item.password_hash = pwd_context.hash(payload.password)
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
        return [
            (
                row[sale_position] if sale_position < len(row) else None,
                row[total_position] if total_position < len(row) else None,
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
        return [
            (
                row[sale_position] if sale_position < len(row) else None,
                row[total_position] if total_position < len(row) else None,
                str(row[status_position]).strip()
                if status_position < len(row) and row[status_position] is not None
                else "",
            )
            for row in sheet.iter_rows(min_row=7, values_only=True)
            if any(value is not None and str(value).strip() for value in row)
        ]
    finally:
        workbook.close()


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
    require_permission("cargas.ver", user)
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
    require_permission("admin", user)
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
    require_permission("admin", user)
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
    require_permission("cargas.subir", user)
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
    require_permission("cargas.subir", user)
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
    require_permission("cruce.ver", user)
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
    require_permission("cruce.ver", user)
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
    require_permission("cruce.ver", user)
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
    db.add_all([ReconRunResult(run_id=run.id, **result) for result in match_rows])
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
    require_permission("cruce.ver", user)
    run = db.query(ReconRun).filter(ReconRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    results = db.query(ReconRunResult).filter(ReconRunResult.run_id == run_id).order_by(
        ReconRunResult.category, ReconRunResult.sale_number
    ).all()
    return [
        {
            "id": item.id,
            "category": item.category,
            "sale_number": item.sale_number,
            "ml_total": item.ml_total,
            "odoo_total": item.odoo_total,
            "ml_row_count": item.ml_row_count,
            "reason": item.reason,
        }
        for item in results
    ]


@app.get("/api/v1/runs/{run_id}/export")
def export_run(run_id: str, db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("cruce.ver", user)
    run = db.query(ReconRun).filter(ReconRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")

    results = db.query(ReconRunResult).filter(
        ReconRunResult.run_id == run_id,
        ReconRunResult.category == "new",
    ).order_by(ReconRunResult.sale_number).all()

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(ODOO_COLUMNS)
    for item in results:
        sheet.append([
            "",
            "",
            "",
            item.sale_number or "",
            item.ml_total or "",
            "Venta nueva",
        ])

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    add_audit(db, user.id, "runs.export", f"Corrida {run_id}: {len(results)} ventas nuevas")
    db.commit()
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="laitled-ventas-nuevas-{run_id[:8]}.xlsx"'},
    )


@app.get("/api/v1/audit")
def list_audit(db: DbSession = Depends(get_db), user: User = Depends(require_user)):
    require_permission("admin", user)
    items = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(200).all()
    return [{"id": item.id, "user_id": item.user_id, "action": item.action, "detail": item.detail, "created_at": item.created_at.isoformat()} for item in items]
