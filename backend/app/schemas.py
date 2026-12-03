from typing import Literal

from pydantic import BaseModel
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
    password: str
    role_ids: list[str] = []
    active: bool = True


class UserUpdate(BaseModel):
    username: str | None = None
    full_name: str | None = None
    password: str | None = None
    role_ids: list[str] | None = None
    active: bool | None = None


class MercadoLibreStatusRuleUpdate(BaseModel):
    id: str
    action: Literal["unconfigured", "cross", "special", "pending"]


class MercadoLibreStatusRulesUpdate(BaseModel):
    rules: list[MercadoLibreStatusRuleUpdate]


class RunExportRequest(BaseModel):
    result_ids: list[str] = Field(min_length=1)
