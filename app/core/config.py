from enum import Enum

from pydantic_settings import BaseSettings, SettingsConfigDict


class InventoryLockStrategy(str, Enum):
    PESSIMISTIC = "pessimistic"
    OPTIMISTIC = "optimistic"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "BazaarAPI"
    debug: bool = False
    database_url: str = "postgresql+asyncpg://bazaar:bazaar@localhost:5432/bazaar"
    test_database_url: str = (
        "postgresql+asyncpg://bazaar:bazaar@localhost:5432/bazaar_test"
    )

    jwt_secret_key: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30

    # pessimistic: SELECT FOR UPDATE (default). optimistic: version-column CAS.
    inventory_lock_strategy: InventoryLockStrategy = InventoryLockStrategy.PESSIMISTIC
    inventory_optimistic_max_retries: int = 5


settings = Settings()
