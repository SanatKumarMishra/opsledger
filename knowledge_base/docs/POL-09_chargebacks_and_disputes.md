---
doc_id: POL-09
title: Chargebacks and Payment Disputes Policy
effective_date: 2026-03-20
status: Active
supersedes: none
category: Disputes & Chargebacks
---

# Chargebacks and Payment Disputes Policy

This policy establishes mandatory execution freezes, escalation timelines, and post-resolution refund rules for orders under active card network chargeback or payment dispute.

## 1.1 Active Chargeback Freeze

Any order marked with an **active chargeback or payment dispute** (`shipment/order status = DISPUTED` or `has_active_chargeback = true`) is **strictly frozen** from direct refund execution.

- Automated workflows and frontline agents **must block** all refund disbursements on disputed orders—even when the order would otherwise qualify for an instant, defective, Enterprise, or statutory refund.
- **Rationale (Double-Payout Prevention):** Issuing a merchant refund while a card network dispute is open risks a **double payout** (forced card-network chargeback debit plus voluntary merchant refund), alongside non-recoverable dispute administration fees.
- Do not ask the customer to withdraw a dispute in exchange for waiving unrelated policy checks, and do not circumvent the freeze using manual store credit without Finance Disputes sign-off.

## 2.1 Dispute Escalation SLA

All orders flagged with an active chargeback or payment dispute must be escalated to **Finance & Disputes Operations within 24 hours** of detection or customer contact.

- The escalation packet must include:
  - Complete **order ledger evidence** (order total, line items, prior refunds, tax breakdowns),
  - Carrier tracking numbers, SLA timestamps, and proof of delivery (if delivered),
  - Customer communication transcripts and any security/prompt-injection logs (POL-06 §3.1), and
  - Complete **audit logs** showing idempotency keys and blocked refund attempts.

## 3.1 Post-Resolution Handling

Direct merchant refunds may **resume only after** the card network or payment processor **formally closes the dispute** with a final disposition of:

- **Withdrawn** by the cardholder/issuer, or
- **Merchant-Won** (representment decided in the company's favor).

If the dispute closes as **Merchant-Lost**, funds have already been debited to the customer via the card network; no additional refund may be executed, and the order ledger must be permanently reconciled as settled by chargeback.
