from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, EmailStr, field_validator
from pydantic import Field


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    token: str
    user: dict


class RoleCreate(BaseModel):
    name: str
    permissions: list[str] = []


class RoleUpdate(BaseModel):
    name: str | None = None
    permissions: list[str] | None = None


class UserCreate(BaseModel):
    username: str
    full_name: str
    email: EmailStr
    role_ids: list[str] = []
    active: bool = True


class UserUpdate(BaseModel):
    username: str | None = None
    full_name: str | None = None
    email: EmailStr | None = None
    role_ids: list[str] | None = None
    active: bool | None = None


class PasswordChange(BaseModel):
    new_password: str = Field(min_length=12, max_length=72)

    @field_validator("new_password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("La contraseña no puede superar 72 bytes")
        return value


class MercadoLibreStatusRuleUpdate(BaseModel):
    id: str
    action: Literal["unconfigured", "cross", "special", "pending"]


class MercadoLibreStatusRulesUpdate(BaseModel):
    rules: list[MercadoLibreStatusRuleUpdate]


class RunExportRequest(BaseModel):
    result_ids: list[str] = Field(min_length=1)


ReferenceOrigin = Literal["Mercado Libre", "Amazon", "Tienda Digital", "TikTok"]
ReferenceStatus = Literal["PENDIENTE", "PAGADO", "EN_PROCESO_EMBALAJE", "ENVIADO", "CANCELADO"]


class ReferenceCreate(BaseModel):
    origin: ReferenceOrigin
    sale_number: str = Field(min_length=1, max_length=60)
    quote_number: str = Field(min_length=1, max_length=60)
    amount: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    postal_code: str | None = Field(default=None, max_length=10)
    street: str | None = Field(default=None, max_length=160)
    exterior_number: str | None = Field(default=None, max_length=40)
    interior_number: str | None = Field(default=None, max_length=40)
    neighborhood: str | None = Field(default=None, max_length=120)
    municipality: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    address_references: str | None = None
    customer_name: str | None = Field(default=None, max_length=120)
    seller_id: str | None = None


class ReferenceUpdate(BaseModel):
    origin: ReferenceOrigin | None = None
    sale_number: str | None = Field(default=None, min_length=1, max_length=60)
    quote_number: str | None = Field(default=None, min_length=1, max_length=60)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=2)
    postal_code: str | None = Field(default=None, max_length=10)
    street: str | None = Field(default=None, max_length=160)
    exterior_number: str | None = Field(default=None, max_length=40)
    interior_number: str | None = Field(default=None, max_length=40)
    neighborhood: str | None = Field(default=None, max_length=120)
    municipality: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    address_references: str | None = None
    customer_name: str | None = Field(default=None, max_length=120)


class ReferenceReason(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class ReferencePacking(BaseModel):
    carrier: str = Field(min_length=1, max_length=60)
    tracking_number: str = Field(min_length=1, max_length=60)


class ReferenceCorrection(BaseModel):
    status: ReferenceStatus
    reason: str = Field(min_length=1, max_length=2000)


class ReferenceCatalogUpdate(BaseModel):
    origins: list[ReferenceOrigin] = Field(min_length=1, max_length=4)
    carriers: list[str] = Field(min_length=1, max_length=40)
    cancellation_reasons: list[str] = Field(min_length=1, max_length=40)
    bank_name: str = Field(max_length=120)
    account_number: str = Field(max_length=40)
    clabe: str = Field(max_length=18)
    account_holder: str = Field(max_length=120)
