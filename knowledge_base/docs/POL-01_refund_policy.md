---
doc_id: POL-01
title: Core Refund Policy
effective_date: 2026-01-15
status: Active (Partially Superseded by POL-10)
supersedes: none
category: Refunds
---

# Core Refund Policy

This policy establishes the baseline operational rules governing customer returns, refunds, restocking deductions, shipping fee eligibility, and payment safeguards across all standard retail channels.

## 1.1 Standard Return Window

The base return window is **30 calendar days** from the confirmed delivery date, or from the original order placement date if the shipment has not yet been delivered. Return requests initiated after calendar day 30 are ineligible under this baseline rule unless extended by an active account tier privilege (POL-03 §3.1) or a dated seasonal addendum (POL-10 §1.1).

- Eligibility is calculated in whole calendar days from `delivery_date` (UTC) to `request_date` (UTC).
- For orders placed between 2026-11-15 and 2026-12-31 inclusive, see POL-10 §1.1 for the 45-calendar-day holiday extension.
- Clearance and final-sale SKUs are subject to payout restrictions defined in POL-08 §1.1.

## 2.1 Opened-Item Restocking Fee

For opened, non-defective items returned **after day 14** from delivery, a **15% restocking fee** applies to the eligible item subtotal. Unopened items returned in original sealed packaging within the 30-day window incur a **0% restocking fee**.

> **Superseded Provision:** Effective **2026-11-15**, this 15% rate is superseded by **POL-10 §1.2**, which raises the Standard-tier restocking fee to **20%**. Pro-tier accounts remain at **10%** (POL-03 §2.1). Confirmed defects (POL-04 §2.1), Enterprise accounts (POL-03 §3.1), and EU/UK statutory 14-day withdrawals (POL-05 §1.1) remain exempt at 0%.

## 3.1 Original Payment Method & Partial Refunds

Approved refunds are issued back to the **original payment method** within **5–7 business days** of approval, subject to issuing bank settlement timelines.

- Partial refunds may **never exceed** the remaining refundable order balance (`order_total - prior_refunds - applicable_fees`).
- Store credit and gift card tenders follow non-cash reversal rules in POL-08 §3.1.
- Active chargeback or disputed orders are strictly frozen per POL-09 §1.1.

## 3.2 Instant Auto-Approval Threshold

Non-Enterprise refunds up to **$250.00** may be queued for standard human approval without secondary escalation. Any non-Enterprise refund exceeding **$250.00** requires a documented manager review note prior to execution.

> **Partially Superseded:** Effective **2026-11-15**, **POL-10 §1.3** lowers this non-Enterprise fast-track human approval threshold from **$250.00 to $150.00**. Refunds exceeding **$500.00** always require Senior Operations / Fraud Review escalation under POL-06 §1.1.

## 4.1 Shipping Fee Non-Refundability

Original outbound shipping charges are **non-refundable** for buyer-remorse or convenience returns. Outbound shipping is refunded at 100% only when the item is confirmed defective (POL-04 §3.1), damaged in transit (POL-02 §3.1), lost by the carrier (POL-02 §2.1), cancelled prior to dispatch (POL-07 §1.1), or returned under EU/UK 14-day statutory withdrawal (POL-05 §1.1).

## 4.2 Double-Refund Prohibition

Every order-mutating refund or cancellation action **must** carry a unique, server-validated **idempotency key**. No order or line-item balance may be refunded more than once for the same refundable amount. Duplicate requests presenting an existing idempotency key must return the original transaction state without initiating a second gateway disbursement.
