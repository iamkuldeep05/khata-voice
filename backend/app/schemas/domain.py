from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import (
    ActionEventType,
    ActorType,
    AlertStatus,
    ApprovalStatus,
    PendingTransactionStatus,
    TransactionStatus,
    TransactionType,
    UserRole,
)


class StoreDoc(BaseModel):
    store_id: str
    name: str
    owner_user_id: str
    currency: str = "INR"
    default_credit_limit_paise: int = Field(ge=0, default=500000)
    pending_ttl_seconds: int = Field(ge=30, default=300)
    created_at: datetime | None = None


class UserDoc(BaseModel):
    user_id: str
    store_id: str
    name: str
    role: UserRole
    phone: str | None = None
    is_active: bool = True


class CustomerDoc(BaseModel):
    customer_id: str
    store_id: str
    name: str
    name_lower: str
    aliases: list[str] = Field(default_factory=list)
    phone: str
    locality: str = ""
    balance_paise: int = Field(ge=0)
    credit_limit_paise: int = Field(ge=0)
    updated_at: datetime | None = None


class InventoryItemDoc(BaseModel):
    product_id: str
    store_id: str
    sku: str
    name: str
    name_lower: str
    aliases: list[str] = Field(default_factory=list)
    unit: str
    unit_price_paise: int = Field(ge=0)
    stock_qty: int = Field(ge=0)
    reorder_threshold: int = Field(ge=0)
    updated_at: datetime | None = None


class PendingItem(BaseModel):
    product_id: str
    product_name: str
    qty_delta: int
    unit_price_paise: int = Field(ge=0)


class PendingTransactionDoc(BaseModel):
    pending_id: str
    store_id: str
    session_id: str
    version: int = Field(ge=1)
    idempotency_key: str
    customer_id: str | None = None
    customer_name: str | None = None
    credit_delta_paise: int = 0
    items: list[PendingItem] = Field(default_factory=list)
    status: PendingTransactionStatus
    requires_approval: bool = False
    approval_id: str | None = None
    confirmed_at: datetime | None = None
    executed_tx_id: str | None = None
    expires_at: datetime
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TransactionItem(BaseModel):
    product_id: str
    product_name: str
    qty_delta: int
    stock_after: int = Field(ge=0)


class TransactionDoc(BaseModel):
    tx_id: str
    store_id: str
    pending_id: str | None = None
    idempotency_key: str
    type: TransactionType
    customer_id: str | None = None
    customer_name: str | None = None
    credit_delta_paise: int = 0
    balance_after_paise: int | None = None
    items: list[TransactionItem] = Field(default_factory=list)
    status: TransactionStatus
    reverses_tx_id: str | None = None
    reversed_by_tx_id: str | None = None
    approved_by: str | None = None
    session_id: str
    created_at: datetime | None = None


class ApprovalDoc(BaseModel):
    approval_id: str
    store_id: str
    pending_id: str
    pending_version: int = Field(ge=1)
    customer_id: str
    customer_name: str
    current_balance_paise: int = Field(ge=0)
    credit_limit_paise: int = Field(ge=0)
    requested_credit_paise: int
    reason: str
    status: ApprovalStatus
    channel: str = "WEB"
    decided_by: str | None = None
    decision_note: str | None = None
    created_at: datetime | None = None
    decided_at: datetime | None = None


class ActionLogDoc(BaseModel):
    log_id: str
    store_id: str
    session_id: str | None = None
    event_type: ActionEventType
    actor: ActorType
    summary: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class ReorderAlertDoc(BaseModel):
    alert_id: str
    store_id: str
    product_id: str
    product_name: str
    stock_qty: int = Field(ge=0)
    reorder_threshold: int = Field(ge=0)
    status: AlertStatus
    created_at: datetime | None = None
    updated_at: datetime | None = None


class SessionDoc(BaseModel):
    session_id: str
    store_id: str
    operator_user_id: str
    status: str
    active_pending_id: str | None = None
    last_committed_tx_id: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None


class MetricDoc(BaseModel):
    metric_id: str
    store_id: str
    session_id: str
    turn_index: int = Field(ge=1)
    first_audio_latency_ms: float = Field(ge=0)
    tool_latency_ms: float | None = None
    interrupted: bool = False
    created_at: datetime | None = None
