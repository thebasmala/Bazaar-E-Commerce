from enum import Enum

from pydantic import BaseModel, EmailStr, Field, model_validator


class RegisterRole(str, Enum):
    BUYER = "buyer"
    SELLER = "seller"


class UserRegister(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: RegisterRole
    store_name: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def seller_requires_store_name(self) -> "UserRegister":
        if self.role == RegisterRole.SELLER and not self.store_name:
            raise ValueError("store_name is required when registering as a seller")
        return self


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserRead(BaseModel):
    id: int
    email: EmailStr
    role: str
    is_active: bool

    model_config = {"from_attributes": True}
