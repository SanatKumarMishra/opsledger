---
doc_id: POL-03
title: Account Tier Benefits and Precedence Policy
effective_date: 2026-03-01
status: Active
supersedes: none
category: Account Tiers
---

# Account Tier Benefits and Precedence Policy

This policy defines return windows, restocking fee rates, return label waivers, and SLA treatment by customer account tier (`STANDARD`, `PRO`, and `ENTERPRISE`).

## 1.1 Standard Tier Benefits

**Standard** accounts receive baseline policy terms:

- **Return Window:** **30 calendar days** from delivery (or order date if undelivered) per POL-01 §1.1, extended to **45 calendar days** for qualifying holiday orders placed between 2026-11-15 and 2026-12-31 under POL-10 §1.1.
- **Restocking Fee:** Subject to baseline opened-item rules after day 14 (15% prior to 2026-11-15 under POL-01 §2.1; **20%** effective 2026-11-15 under POL-10 §1.2).
- **Return Label Fee:** Flat **$9.95** on buyer-remorse returns (POL-02 §4.1).
- **Approval Threshold:** Subject to non-Enterprise manager note limits (POL-01 §3.2 / POL-10 §1.3).

## 2.1 Pro Tier Benefits

**Pro** accounts receive enhanced return flexibility and fee reductions:

- **Return Window:** **30 calendar days** standard, extended to **45 calendar days** during the POL-10 §1.1 holiday window (2026-11-15 through 2026-12-31).
- **Return Label Fee:** **Waived ($0.00)** on all eligible returns (POL-02 §4.1).
- **Restocking Fee:** Reduced **10% restocking fee** on opened, non-defective items returned after day 14. Effective 2026-11-15, the Pro rate remains **10%** and is **not** increased to 20% under POL-10 §1.2.
- **Approval Threshold:** Pro accounts remain non-Enterprise for manager review and fraud thresholds (POL-10 §1.3, POL-06 §1.1).

## 3.1 Enterprise Tier Benefits

**Enterprise** accounts receive premier commercial return protections:

- **Return Window:** **45 calendar days** standard year-round, regardless of holiday dates.
- **Restocking Fee:** **0% restocking fee on ALL eligible returns**, including opened non-defective items returned after day 14.
- **Return Label Fee:** **Waived ($0.00)** on all eligible returns.
- **Priority SLA Handling:** Enterprise refund and dispute tickets are routed to the priority operations queue for expedited verification. Note that high-value fraud controls over **$500.00** (POL-06 §1.1) and active chargeback freezes (POL-09 §1.1) still apply.

## 3.2 Precedence of Tier Exemptions

Account tier exemptions for **Enterprise** (**0% restocking fee**) and **Pro** (**10% reduced restocking fee**) explicitly **override** general Standard-tier restocking fee rates in both **POL-01 §2.1** and **POL-10 §1.2**. Policy evaluation engines must check `account_tier` before applying any general restocking deduction.
