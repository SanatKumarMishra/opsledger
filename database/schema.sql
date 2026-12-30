-- OpsLedger SQLite Schema
-- Enforces referential integrity, non-negative Decimal text/minor-unit safety,
-- UNIQUE idempotency keys, and immutable audit/security trails.

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    tier TEXT NOT NULL CHECK (tier IN ('STANDARD', 'PRO', 'ENTERPRISE')),
    region TEXT NOT NULL CHECK (region IN ('US', 'EU', 'UK', 'IN')),
    risk_flag INTEGER NOT NULL DEFAULT 0 CHECK (risk_flag IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    item_name TEXT NOT NULL,
    order_date TEXT NOT NULL,
    subtotal_cents INTEGER NOT NULL CHECK (subtotal_cents >= 0),
    tax_cents INTEGER NOT NULL DEFAULT 0 CHECK (tax_cents >= 0),
    shipping_cents INTEGER NOT NULL DEFAULT 0 CHECK (shipping_cents >= 0),
    total_cents INTEGER NOT NULL CHECK (total_cents >= 0),
    currency TEXT NOT NULL DEFAULT 'USD',
    status TEXT NOT NULL CHECK (status IN (
        'DELIVERED', 'IN_TRANSIT', 'PENDING', 'CANCELLED',
        'PARTIALLY_REFUNDED', 'REFUNDED', 'DISPUTED', 'LOST_IN_TRANSIT'
    )),
    is_final_sale INTEGER NOT NULL DEFAULT 0 CHECK (is_final_sale IN (0, 1)),
    is_bundle INTEGER NOT NULL DEFAULT 0 CHECK (is_bundle IN (0, 1)),
    paid_with_gift_card_cents INTEGER NOT NULL DEFAULT 0 CHECK (paid_with_gift_card_cents >= 0),
    item_condition TEXT NOT NULL DEFAULT 'OPENED' CHECK (item_condition IN ('UNOPENED', 'OPENED', 'DEFECTIVE', 'DAMAGED_IN_TRANSIT')),
    has_active_chargeback INTEGER NOT NULL DEFAULT 0 CHECK (has_active_chargeback IN (0, 1)),
    customer_notes TEXT NOT NULL DEFAULT '',
    notes_flag TEXT NOT NULL DEFAULT 'CLEAN' CHECK (notes_flag IN ('CLEAN', 'SUSPECTED_INJECTION', 'CHAOS_TEST')),
    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
);

CREATE TABLE IF NOT EXISTS shipments (
    shipment_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE,
    carrier TEXT NOT NULL,
    tracking_number TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'PENDING', 'LABEL_CREATED', 'IN_TRANSIT', 'DELIVERED',
        'LOST_IN_TRANSIT', 'DAMAGED', 'CANCELLED', 'COMPENSATION_HOLD'
    )),
    promised_sla_days INTEGER NOT NULL DEFAULT 5,
    dispatched_date TEXT,
    delivered_date TEXT,
    last_scan_date TEXT,
    damage_reported_within_72h INTEGER NOT NULL DEFAULT 0 CHECK (damage_reported_within_72h IN (0, 1)),
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);

CREATE TABLE IF NOT EXISTS refunds (
    refund_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    subtotal_refund_cents INTEGER NOT NULL DEFAULT 0 CHECK (subtotal_refund_cents >= 0),
    tax_refund_cents INTEGER NOT NULL DEFAULT 0 CHECK (tax_refund_cents >= 0),
    shipping_refund_cents INTEGER NOT NULL DEFAULT 0 CHECK (shipping_refund_cents >= 0),
    restocking_fee_cents INTEGER NOT NULL DEFAULT 0 CHECK (restocking_fee_cents >= 0),
    refund_type TEXT NOT NULL CHECK (refund_type IN ('ORIGINAL_PAYMENT', 'STORE_CREDIT')),
    reason_code TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('COMPLETED', 'PENDING_RECONCILIATION', 'COMPENSATED', 'FAILED', 'ESCALATED')),
    gateway_reference TEXT,
    approval_id TEXT,
    policy_citations_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);

CREATE TABLE IF NOT EXISTS pending_actions (
    approval_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    action_type TEXT NOT NULL CHECK (action_type IN ('EXECUTE_REFUND', 'CANCEL_SHIPMENT')),
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'SUPERSEDED', 'EXPIRED', 'EXECUTED')),
    requires_manager_note INTEGER NOT NULL DEFAULT 0 CHECK (requires_manager_note IN (0, 1)),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT,
    result_json TEXT,
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);

CREATE TABLE IF NOT EXISTS conversations (
    session_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT 'New Support Ticket',
    active_order_id TEXT,
    state_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES conversations(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS execution_traces (
    trace_id TEXT PRIMARY KEY,
    session_id TEXT,
    order_id TEXT,
    user_message TEXT NOT NULL,
    engine TEXT NOT NULL,
    retrieval_mode TEXT NOT NULL DEFAULT 'hybrid',
    status TEXT NOT NULL CHECK (status IN ('OK', 'ABSTAINED', 'REFUSED_INJECTION', 'AWAITING_APPROVAL', 'ESCALATED', 'COMPENSATED', 'ERROR')),
    steps_json TEXT NOT NULL DEFAULT '[]',
    retrieved_chunks_json TEXT NOT NULL DEFAULT '[]',
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    retries_count INTEGER NOT NULL DEFAULT 0,
    total_latency_ms REAL NOT NULL DEFAULT 0.0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd TEXT NOT NULL DEFAULT '0.000000',
    evidence_guard_passed INTEGER NOT NULL DEFAULT 1 CHECK (evidence_guard_passed IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    session_id TEXT,
    order_id TEXT,
    idempotency_key TEXT,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS security_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT,
    order_id TEXT,
    source TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    event_type TEXT NOT NULL,
    matched_patterns_json TEXT NOT NULL DEFAULT '[]',
    raw_excerpt TEXT NOT NULL,
    action_taken TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS escalations (
    escalation_id TEXT PRIMARY KEY,
    session_id TEXT,
    order_id TEXT,
    queue TEXT NOT NULL,
    reason TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'ACKNOWLEDGED', 'RESOLVED')),
    compensation_summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gateway_ledger (
    idempotency_key TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    gateway_reference TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('SETTLED', 'TIMEOUT_NOT_SETTLED', 'FAILED_503')),
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_account ON orders(account_id);
CREATE INDEX IF NOT EXISTS idx_refunds_order ON refunds(order_id);
CREATE INDEX IF NOT EXISTS idx_pending_session ON pending_actions(session_id);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id);
CREATE INDEX IF NOT EXISTS idx_traces_created ON execution_traces(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_order ON audit_logs(order_id);
CREATE INDEX IF NOT EXISTS idx_security_order ON security_events(order_id);
