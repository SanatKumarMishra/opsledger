---
doc_id: POL-07
title: Order Cancellation and In-Transit Interception Policy
effective_date: 2026-02-20
status: Active
supersedes: none
category: Cancellations
---

# Order Cancellation and In-Transit Interception Policy

This policy governs cancellation eligibility across shipment lifecycle states, carrier interception fees, and atomic state recovery when cancellation and refund calls diverge.

## 1.1 Pre-Dispatch Cancellation

Orders with a shipment status of **`PENDING`** or **`LABEL_CREATED`** (prior to physical carrier handoff/origin scan) may be cancelled **free of charge**.

- Pre-dispatch cancellations qualify for a **100% full refund**, including **original outbound shipping charges**, with a **0% restocking fee** and **$0.00 return/interception fee**.
- Standard double-refund and idempotency protections (POL-01 §4.2) and active dispute freezes (POL-09 §1.1) apply to all cancellation refunds.

## 2.1 In-Transit Interception

Orders with a shipment status of **`IN_TRANSIT`** cannot be cancelled locally and require an active **carrier interception / Return-to-Sender (RTS)** request.

- A **$12.00 interception fee** applies to **Standard** tier accounts for discretionary in-transit cancellations.
- Interception fees are **not guaranteed** to succeed once a parcel reaches final-mile sorting; if interception fails, the customer must follow standard return procedures upon delivery.
- **Conflict Resolution (SLA Breach):** If the shipment is already delayed past its promised delivery SLA or qualifies as lost in transit under **POL-02 §2.1**, the **$12.00 interception fee is waived**. Policy conflict resolves strictly **in favor of the customer** when the carrier SLA is breached.

## 3.1 Atomic Cancel-and-Refund Rule

Cancelling a shipment with the warehouse/carrier and issuing a payment refund via the gateway are **two separate external operations**.

- If shipment cancellation succeeds **but the refund call times out or fails**, the system must **NEVER leave a silent half-finished state** (order cancelled with customer funds unreturned).
- On partial failure, the workflow must:
  1. Immediately query and **reconcile the payment gateway outcome** using the original idempotency key (POL-01 §4.2).
  2. Apply compensating transaction logic or place the shipment/order explicitly into **`COMPENSATION_HOLD`** status to prevent automated re-dispatch or double payout.
  3. **Escalate immediately to Finance Ops** with the carrier cancellation ID, gateway timeout trace, and idempotency key for manual settlement verification.
