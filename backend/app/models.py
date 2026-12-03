import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Table, Text, UniqueConstraint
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
    password_hash = Column(String, nullable=False)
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
