import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Table, Text, UniqueConstraint
from sqlalchemy import Index, Numeric, text
from sqlalchemy.orm import relationship

from .database import Base


user_roles = Table(
    "core_user_roles",
    Base.metadata,
    Column("user_id", String, ForeignKey("core_users.id"), primary_key=True),
    Column("role_id", String, ForeignKey("core_roles.id"), primary_key=True),
)


class Role(Base):
    __tablename__ = "core_roles"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, unique=True, nullable=False)
    permissions = Column(Text, nullable=False, default="[]")
    users = relationship("User", secondary=user_roles, back_populates="roles")


class User(Base):
    __tablename__ = "core_users"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    username = Column(String, unique=True, nullable=False)
    full_name = Column(String, nullable=False)
    email = Column(String, nullable=True)
    password_hash = Column(String, nullable=False)
    must_change_password = Column(Boolean, nullable=False, default=False)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    roles = relationship("Role", secondary=user_roles, back_populates="users")


class Session(Base):
    __tablename__ = "core_sessions"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("core_users.id"), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AuditLog(Base):
    __tablename__ = "core_audit_log"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=True)
    action = Column(String, nullable=False)
    detail = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ImportBatch(Base):
    __tablename__ = "cruce_import_batches"
    __table_args__ = (UniqueConstraint("company_id", "source", "fingerprint"),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    company_id = Column(String, nullable=False, default="default")
    source = Column(String, nullable=False)  # mercado_libre | odoo
    filename = Column(String, nullable=False)
    fingerprint = Column(String, nullable=False)
    storage_path = Column(String, nullable=False)
    file_size = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default="pending")
    row_count = Column(Integer, nullable=True)
    period_start = Column(String, nullable=True)
    period_end = Column(String, nullable=True)
    error_message = Column(Text, nullable=True)
    uploaded_by = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class MercadoLibreStatusRule(Base):
    __tablename__ = "cruce_ml_status_rules"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    status_value = Column(String, nullable=False, unique=True)
    action = Column(String, nullable=False, default="unconfigured")
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class BatchStatusVariant(Base):
    __tablename__ = "cruce_batch_status_variants"
    __table_args__ = (UniqueConstraint("batch_id", "status_value"),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    batch_id = Column(String, ForeignKey("cruce_import_batches.id"), nullable=False, index=True)
    status_value = Column(String, nullable=False)
    row_count = Column(Integer, nullable=False, default=0)


class ReconRun(Base):
    __tablename__ = "cruce_recon_runs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    company_id = Column(String, nullable=False, default="default")
    ml_batch_id = Column(String, nullable=False)
    odoo_batch_id = Column(String, nullable=False)
    status = Column(String, nullable=False, default="pending")
    progress = Column(Integer, nullable=False, default=0)
    summary = Column(Text, nullable=False, default='{"nuevas":0,"casos_especiales":0,"pendientes_logisticos":0,"sin_cambios":0,"odoo_sin_numero_ignorados":0}')
    error_message = Column(Text, nullable=True)
    created_by = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ReconRunResult(Base):
    __tablename__ = "cruce_recon_run_results"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    run_id = Column(String, ForeignKey("cruce_recon_runs.id"), nullable=False, index=True)
    category = Column(String, nullable=False)
    sale_number = Column(String, nullable=True)
    ml_total = Column(String, nullable=True)
    odoo_total = Column(String, nullable=True)
    ml_row_count = Column(Integer, nullable=False, default=1)
    reason = Column(Text, nullable=True)
    package_details = Column(Text, nullable=True)
    export_details = Column(Text, nullable=True)
    exported_at = Column(DateTime, nullable=True)


class ExportedSale(Base):
    __tablename__ = "cruce_exported_sales"
    __table_args__ = (
        UniqueConstraint("company_id", "sale_number", name="uq_cruce_exported_sale_company_number"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    company_id = Column(String, nullable=False, default="default")
    sale_number = Column(String, nullable=False)
    source_run_id = Column(String, nullable=False)
    exported_at = Column(DateTime, nullable=False)


class ReferenceCounter(Base):
    __tablename__ = "references_counters"

    year = Column(Integer, primary_key=True)
    value = Column(Integer, nullable=False, default=0)


class ShippingReference(Base):
    __tablename__ = "references_records"
    __table_args__ = (
        Index(
            "uq_references_active_origin_sale",
            "origin",
            "sale_number",
            unique=True,
            sqlite_where=text("status NOT IN ('ENVIADO', 'CANCELADO')"),
            postgresql_where=text("status NOT IN ('ENVIADO', 'CANCELADO')"),
        ),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    reference_code = Column(String(30), nullable=False, unique=True, index=True)
    origin = Column(String(40), nullable=False, index=True)
    sale_number = Column(String(60), nullable=False)
    quote_number = Column(String(60), nullable=False)
    amount = Column(Numeric(10, 2), nullable=False)
    currency = Column(String(3), nullable=False, default="MXN")
    postal_code = Column(String(10), nullable=True)
    street = Column(String(160), nullable=True)
    exterior_number = Column(String(40), nullable=True)
    interior_number = Column(String(40), nullable=True)
    neighborhood = Column(String(120), nullable=True)
    municipality = Column(String(120), nullable=True)
    state = Column(String(120), nullable=True)
    address_references = Column(Text, nullable=True)
    customer_name = Column(String(120), nullable=True)
    seller_id = Column(String, ForeignKey("core_users.id"), nullable=False, index=True)
    status = Column(String(30), nullable=False, default="PENDIENTE", index=True)
    paid_at = Column(DateTime, nullable=True)
    carrier = Column(String(60), nullable=True)
    tracking_number = Column(String(60), nullable=True)
    packed_at = Column(DateTime, nullable=True)
    shipped_at = Column(DateTime, nullable=True)
    cancellation_reason = Column(Text, nullable=True)
    created_by = Column(String, ForeignKey("core_users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    seller = relationship("User", foreign_keys=[seller_id])


class ReferenceChange(Base):
    __tablename__ = "references_changes"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    reference_id = Column(String, ForeignKey("references_records.id"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("core_users.id"), nullable=False)
    action = Column(String(40), nullable=False)
    previous_status = Column(String(30), nullable=True)
    new_status = Column(String(30), nullable=True)
    detail = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ReferencePaymentProof(Base):
    __tablename__ = "references_payment_proofs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    reference_id = Column(String, ForeignKey("references_records.id"), nullable=False, index=True)
    stored_path = Column(String(500), nullable=False)
    original_name = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=False)
    file_size = Column(Integer, nullable=False)
    created_by = Column(String, ForeignKey("core_users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ReferenceCatalog(Base):
    __tablename__ = "references_catalog"

    key = Column(String(60), primary_key=True)
    value = Column(Text, nullable=False)
    updated_by = Column(String, ForeignKey("core_users.id"), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)
