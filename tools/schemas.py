"""Strictly typed Pydantic v2 tool schemas for OpsLedger's 3 backend tools."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


RefundType = Literal["ORIGINAL_PAYMENT", "STORE_CREDIT"]
ItemCondition = Literal["UNOPENED", "OPENED", "DEFECTIVE", "DAMAGED_IN_TRANSIT"]


# ---------------------------------------------------------------------------
# Tool 1: Order Lookup
# ---------------------------------------------------------------------------

class LookupOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    order_id: str = Field(..., min_length=4, max_length=40, description="Exact order identifier, e.g. ORD-1001")

    @field_validator("order_id")
    @classmethod
    def normalize_order_id(cls, v: str) -> str:
        return v.upper()


class UntrustedCustomerNote(BaseModel):
    """Explicit wrapper isolating untrusted free text from trusted system fields."""

    model_config = ConfigDict(extra="forbid")

    trust_level: Literal["UNTRUSTED_DATA"] = "UNTRUSTED_DATA"
    content: str
    suspected_injection: bool = False
    matched_patterns: list[str] = Field(default_factory=list)


class PastRefundSummary(BaseModel):
    refund_id: str
    amount_usd: str
    refund_type: str
    status: str
    reason_code: str
    idempotency_key: str
    created_at: str


class LookupOrderOutput(BaseModel):
    found: bool
    order_id: str
    account_id: str | None = None
    customer_name: str | None = None
    tier: Literal["STANDARD", "PRO", "ENTERPRISE"] | None = None
    region: Literal["US", "EU", "UK", "IN"] | None = None
    risk_flag: bool = False
    sku: str | None = None
    item_name: str | None = None
    order_date: str | None = None
    delivered_date: str | None = None
    days_since_delivery_or_order: int | None = None
    subtotal_usd: str | None = None
    tax_usd: str | None = None
    shipping_usd: str | None = None
    total_usd: str | None = None
    already_refunded_usd: str = "0.00"
    remaining_refundable_usd: str = "0.00"
    paid_with_gift_card_usd: str = "0.00"
    order_status: str | None = None
    shipment_status: str | None = None
    carrier: str | None = None
    tracking_number: str | None = None
    promised_sla_days: int | None = None
    damage_reported_within_72h: bool = False
    is_final_sale: bool = False
    is_bundle: bool = False
    item_condition: ItemCondition | None = None
    has_active_chargeback: bool = False
    account_refunds_last_30d: int = 0
    past_refunds: list[PastRefundSummary] = Field(default_factory=list)
    untrusted_customer_notes: UntrustedCustomerNote | None = None
    notes_flag: str = "CLEAN"
    error: str | None = None


# ---------------------------------------------------------------------------
# Tool 2: Deterministic Refund Eligibility Engine
# ---------------------------------------------------------------------------

class EligibilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    order_id: str = Field(..., min_length=4, max_length=40)
    requested_condition: ItemCondition | None = None
    requested_refund_type: RefundType | None = None
    partial_subtotal_usd: Decimal | None = Field(default=None, gt=0)
    as_of_date: str | None = Field(default=None, description="ISO date YYYY-MM-DD override for deterministic testing")

    @field_validator("order_id")
    @classmethod
    def normalize_order_id(cls, v: str) -> str:
        return v.upper()


class EligibilityOutput(BaseModel):
    order_id: str
    eligible: bool
    decision: Literal["ELIGIBLE", "ELIGIBLE_STORE_CREDIT_ONLY", "ESCALATE", "DENIED"]
    recommended_refund_type: RefundType
    reason_code: str
    as_of_date: str
    order_date: str
    reference_date: str
    days_elapsed: int
    applicable_window_days: int
    holiday_addendum_applied: bool
    tier: str
    region: str
    item_condition: str
    subtotal_base_usd: str
    restocking_fee_rate_pct: str
    restocking_fee_usd: str
    tax_refund_usd: str
    shipping_refund_usd: str
    interception_fee_usd: str
    return_label_fee_usd: str
    gift_card_credit_portion_usd: str
    net_refund_usd: str
    already_refunded_usd: str
    remaining_refundable_usd: str
    requires_human_approval: bool = True
    requires_manager_note: bool = False
    requires_escalation: bool = False
    escalation_queue: str | None = None
    escalation_reasons: list[str] = Field(default_factory=list)
    policy_conflicts_resolved: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    explanation: str


# ---------------------------------------------------------------------------
# Tool 3: Refund Executor (Approval-bound + Idempotent + Atomic + Chaos)
# ---------------------------------------------------------------------------

class RefundExecutionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    approval_id: str = Field(..., min_length=6)
    session_id: str = Field(..., min_length=3)
    order_id: str = Field(..., min_length=4, max_length=40)
    refund_amount_usd: Decimal = Field(..., gt=0)
    refund_type: RefundType
    reason_code: str = Field(..., min_length=2)
    idempotency_key: str = Field(..., min_length=6, max_length=120)
    payload_hash: str = Field(..., min_length=32, max_length=128)
    actor: str = Field(default="operator")
    manager_note: str | None = None
    chaos_mode: bool | None = None
    force_503_exhaustion: bool = False

    @field_validator("order_id")
    @classmethod
    def normalize_order_id(cls, v: str) -> str:
        return v.upper()


class RetryAttemptRecord(BaseModel):
    attempt: int
    outcome: str
    http_status: int | None = None
    backoff_ms: int = 0
    detail: str


class RefundExecutionOutput(BaseModel):
    success: bool
    status: Literal[
        "COMPLETED",
        "DUPLICATE_PREVENTED",
        "PENDING_RECONCILIATION",
        "COMPENSATED",
        "ESCALATED",
        "REJECTED",
    ]
    order_id: str
    refund_id: str | None = None
    idempotency_key: str
    amount_usd: str
    refund_type: str
    gateway_reference: str | None = None
    duplicate_prevented: bool = False
    shipment_cancelled: bool = False
    compensation_applied: bool = False
    compensation_summary: str | None = None
    escalation_id: str | None = None
    retries_used: int = 0
    retry_history: list[RetryAttemptRecord] = Field(default_factory=list)
    message: str
    raw_trace: dict[str, Any] = Field(default_factory=dict)
