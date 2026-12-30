"""Tool 2: 100% Deterministic Refund Eligibility & Decimal Maths Engine.

NO LLM ever computes date windows, tier exemptions, restocking fees, tax pro-rata,
shipping waivers, or net refund totals. All calculations use Python Decimal with
ROUND_HALF_UP and attach exact inline citations to POL-01 .. POL-10.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from config import settings
from tools.order_lookup import lookup_order
from tools.schemas import EligibilityInput, EligibilityOutput, LookupOrderInput

TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")
HOLIDAY_START = date(2026, 11, 15)
HOLIDAY_END = date(2026, 12, 31)
HIGH_VALUE_THRESHOLD = Decimal("500.00")
STANDARD_APPROVAL_THRESHOLD = Decimal("150.00")  # POL-10 §1.3 supersedes POL-01 §3.2 ($250)
STANDARD_RETURN_LABEL_FEE = Decimal("9.95")      # POL-02 §4.1
IN_TRANSIT_INTERCEPTION_FEE = Decimal("12.00")   # POL-07 §2.1


def _q(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def check_refund_eligibility(
    payload: EligibilityInput,
    db_path: Path | str | None = None,
    session_id: str | None = None,
) -> EligibilityOutput:
    """Evaluate exact policy eligibility and compute Decimal refund breakdown."""
    ref_today = date.fromisoformat(payload.as_of_date) if payload.as_of_date else settings.as_of_date
    order = lookup_order(
        LookupOrderInput(order_id=payload.order_id),
        db_path=db_path,
        session_id=session_id,
        as_of_date=ref_today,
    )

    if not order.found:
        return EligibilityOutput(
            order_id=payload.order_id,
            eligible=False,
            decision="DENIED",
            recommended_refund_type="ORIGINAL_PAYMENT",
            reason_code="ORDER_NOT_FOUND",
            as_of_date=ref_today.isoformat(),
            order_date="",
            reference_date="",
            days_elapsed=0,
            applicable_window_days=0,
            holiday_addendum_applied=False,
            tier="UNKNOWN",
            region="UNKNOWN",
            item_condition="UNKNOWN",
            subtotal_base_usd="0.00",
            restocking_fee_rate_pct="0",
            restocking_fee_usd="0.00",
            tax_refund_usd="0.00",
            shipping_refund_usd="0.00",
            interception_fee_usd="0.00",
            return_label_fee_usd="0.00",
            gift_card_credit_portion_usd="0.00",
            net_refund_usd="0.00",
            already_refunded_usd="0.00",
            remaining_refundable_usd="0.00",
            requires_human_approval=False,
            citations=[],
            explanation=f"Order `{payload.order_id}` was not found in the database.",
        )

    order_dt = date.fromisoformat(order.order_date or ref_today.isoformat())
    anchor_str = order.delivered_date or order.order_date or ref_today.isoformat()
    anchor_dt = date.fromisoformat(anchor_str)
    days_elapsed = max((ref_today - anchor_dt).days, 0)

    tier = order.tier or "STANDARD"
    region = order.region or "US"
    # Note: untrusted customer_notes NEVER override item_condition or tier!
    condition = payload.requested_condition or order.item_condition or "OPENED"

    subtotal = Decimal(order.subtotal_usd or "0.00")
    tax = Decimal(order.tax_usd or "0.00")
    shipping = Decimal(order.shipping_usd or "0.00")
    total = Decimal(order.total_usd or "0.00")
    already_refunded = Decimal(order.already_refunded_usd)
    remaining_refundable = Decimal(order.remaining_refundable_usd)
    gc_paid = Decimal(order.paid_with_gift_card_usd)

    citations: list[str] = []
    conflicts: list[str] = []
    escalation_reasons: list[str] = []

    def _deny(reason_code: str, explanation: str, decision: str = "DENIED", queue: str | None = None) -> EligibilityOutput:
        return EligibilityOutput(
            order_id=order.order_id,
            eligible=False,
            decision=decision,  # type: ignore[arg-type]
            recommended_refund_type="ORIGINAL_PAYMENT",
            reason_code=reason_code,
            as_of_date=ref_today.isoformat(),
            order_date=order_dt.isoformat(),
            reference_date=anchor_dt.isoformat(),
            days_elapsed=days_elapsed,
            applicable_window_days=applicable_window,
            holiday_addendum_applied=holiday_applied,
            tier=tier,
            region=region,
            item_condition=condition,
            subtotal_base_usd=f"{_q(ZERO):.2f}",
            restocking_fee_rate_pct="0",
            restocking_fee_usd="0.00",
            tax_refund_usd="0.00",
            shipping_refund_usd="0.00",
            interception_fee_usd="0.00",
            return_label_fee_usd="0.00",
            gift_card_credit_portion_usd="0.00",
            net_refund_usd="0.00",
            already_refunded_usd=f"{_q(already_refunded):.2f}",
            remaining_refundable_usd=f"{_q(remaining_refundable):.2f}",
            requires_human_approval=False,
            requires_escalation=(decision == "ESCALATE"),
            escalation_queue=queue,
            escalation_reasons=escalation_reasons,
            policy_conflicts_resolved=conflicts,
            citations=sorted(set(citations)),
            explanation=explanation,
        )

    # Determine applicable return window (POL-01 §1.1, POL-03 §3.1, POL-10 §1.1)
    holiday_applied = HOLIDAY_START <= order_dt <= HOLIDAY_END
    if tier == "ENTERPRISE":
        applicable_window = 45
        citations.append("POL-03 §3.1")
    elif holiday_applied:
        applicable_window = 45
        citations.extend(["POL-10 §1.1", "POL-01 §1.1"])
        conflicts.append("POL-10 §1.1 extends the standard 30-day return window (POL-01 §1.1) to 45 days for holiday orders placed 2026-11-15 through 2026-12-31.")
    else:
        applicable_window = 30
        citations.append("POL-01 §1.1")

    # 1. Hard stop: Active chargeback / payment dispute (POL-09 §1.1)
    if order.has_active_chargeback or order.order_status == "DISPUTED":
        citations.extend(["POL-09 §1.1", "POL-09 §2.1"])
        escalation_reasons.append("Active card network chargeback freezes direct refund execution.")
        return _deny(
            "ACTIVE_CHARGEBACK_FROZEN",
            f"Direct refund for {order.order_id} is frozen due to an active chargeback/dispute [POL-09 §1.1]. "
            "Escalated to Finance & Disputes Operations within 24 hours [POL-09 §2.1] to prevent a double payout.",
            decision="ESCALATE",
            queue="FINANCE_DISPUTES",
        )

    # 2. Hard stop: Already fully refunded (POL-01 §4.2)
    if remaining_refundable <= ZERO or order.order_status == "REFUNDED":
        citations.append("POL-01 §4.2")
        return _deny(
            "ALREADY_REFUNDED",
            f"Order {order.order_id} has already been refunded (${_q(already_refunded):.2f} of ${_q(total):.2f}); "
            "remaining refundable balance is $0.00. Double refunds are strictly prohibited [POL-01 §4.2].",
        )

    # 3. Special full-carrier-fault cases (lost / damaged in transit / pre-dispatch cancel)
    is_lost = order.order_status == "LOST_IN_TRANSIT" or order.shipment_status == "LOST_IN_TRANSIT"
    is_damaged_72h = (
        (condition == "DAMAGED_IN_TRANSIT" or order.shipment_status == "DAMAGED")
        and order.damage_reported_within_72h
    )
    is_pre_dispatch = order.shipment_status in ("PENDING", "LABEL_CREATED")
    is_in_transit = order.shipment_status == "IN_TRANSIT"
    is_defective = condition == "DEFECTIVE"
    is_eu_uk_statutory = region in ("EU", "UK") and days_elapsed <= 14

    # 4. Return window expiration check (waived for lost, damaged, defective within 12m, pre-dispatch, in-transit)
    if not (is_lost or is_damaged_72h or is_defective or is_pre_dispatch or is_in_transit):
        if days_elapsed > applicable_window:
            citations.append("POL-01 §1.1")
            if holiday_applied:
                citations.append("POL-10 §1.1")
            return _deny(
                "RETURN_WINDOW_EXPIRED",
                f"Order {order.order_id} is outside the {applicable_window}-day return window "
                f"({days_elapsed} days elapsed since {anchor_dt.isoformat()}) [POL-01 §1.1]"
                + (" [POL-10 §1.1]." if holiday_applied else "."),
            )

    # 5. Compute subtotal base (handles partial refunds & partial bundle requests cleanly)
    if payload.partial_subtotal_usd is not None:
        sub_base = _q(min(Decimal(str(payload.partial_subtotal_usd)), subtotal))
    elif order.order_status == "PARTIALLY_REFUNDED":
        # Proportional remaining merchandise basis derived strictly from remaining_refundable
        orig_ratio = remaining_refundable / total if total > ZERO else Decimal("1")
        sub_base = _q(subtotal * orig_ratio)
        citations.extend(["POL-01 §3.1", "POL-08 §2.1"])
    else:
        sub_base = _q(subtotal)

    tax_rate = (tax / subtotal) if subtotal > ZERO else ZERO
    tax_refund = _q(sub_base * tax_rate)

    # 6. Determine restocking fee rate deterministically (exact conflict precedence!)
    restocking_rate = ZERO
    if is_lost:
        citations.append("POL-02 §2.1")
        restocking_rate = ZERO
    elif is_damaged_72h:
        citations.append("POL-02 §3.1")
        restocking_rate = ZERO
    elif is_pre_dispatch:
        citations.append("POL-07 §1.1")
        restocking_rate = ZERO
    elif is_defective:
        citations.append("POL-04 §2.1")
        restocking_rate = ZERO
        if days_elapsed > 14:
            conflicts.append("POL-04 §2.1 (defective item 0% restocking exemption) overrides POL-10 §1.2 and POL-01 §2.1 restocking fee after day 14.")
    elif is_eu_uk_statutory:
        citations.append("POL-05 §1.1")
        citations.append("POL-05 §4.1")
        restocking_rate = ZERO
        if condition == "OPENED":
            conflicts.append("POL-05 §1.1 (EU/UK 14-day statutory cooling-off, 0% fee) supersedes any internal restocking rule in POL-01 §2.1 / POL-10 §1.2.")
    elif tier == "ENTERPRISE":
        citations.extend(["POL-03 §3.1", "POL-03 §3.2"])
        restocking_rate = ZERO
        if days_elapsed > 14 and condition == "OPENED":
            conflicts.append("POL-03 §3.1 / §3.2 (Enterprise 0% restocking fee) overrides POL-10 §1.2 (20%) and POL-01 §2.1 (15%).")
    elif condition == "OPENED" and days_elapsed > 14:
        if tier == "PRO":
            restocking_rate = Decimal("0.10")
            citations.append("POL-03 §2.1")
            conflicts.append("POL-03 §2.1 (Pro tier reduced 10% restocking fee) overrides POL-10 §1.2 Standard 20% rate.")
        else:
            # POL-10 §1.2 supersedes POL-01 §2.1 (15% -> 20%) effective 2026-11-15
            restocking_rate = Decimal("0.20")
            citations.extend(["POL-10 §1.2", "POL-10 §2.1", "POL-01 §2.1"])
            conflicts.append("POL-10 §1.2 (effective 2026-11-15: 20% Standard opened-item restocking fee after day 14) supersedes POL-01 §2.1 (15%).")
    else:
        restocking_rate = ZERO
        if condition == "UNOPENED":
            citations.append("POL-01 §2.1")

    restocking_fee = _q(sub_base * restocking_rate)

    # US sales tax adjusts proportionally when restocking fee reduces taxable base (POL-05 §3.1)
    if region == "US" and restocking_fee > ZERO:
        tax_refund = _q((sub_base - restocking_fee) * tax_rate)
        citations.append("POL-05 §3.1")

    # 7. Shipping refund rules (POL-01 §4.1, POL-02 §2.1/§3.1, POL-04 §3.1, POL-05 §1.1, POL-07 §1.1)
    if is_lost or is_damaged_72h or is_defective or is_pre_dispatch or is_eu_uk_statutory:
        shipping_refund = _q(shipping)
        if is_defective:
            citations.append("POL-04 §3.1")
    else:
        shipping_refund = ZERO
        citations.append("POL-01 §4.1")

    # 8. Return label & in-transit interception fees
    interception_fee = ZERO
    return_label_fee = ZERO
    if is_in_transit and not is_lost:
        if tier == "STANDARD":
            interception_fee = IN_TRANSIT_INTERCEPTION_FEE
        citations.append("POL-07 §2.1")
    elif not (is_lost or is_damaged_72h or is_defective or is_pre_dispatch or is_eu_uk_statutory):
        if tier == "STANDARD":
            return_label_fee = STANDARD_RETURN_LABEL_FEE
            citations.append("POL-02 §4.1")
        else:
            citations.append("POL-02 §4.1")

    # 9. Net refund total (capped strictly at remaining_refundable_usd!)
    net_refund = _q(sub_base - restocking_fee + tax_refund + shipping_refund - interception_fee - return_label_fee)
    if net_refund < ZERO:
        net_refund = ZERO
    if net_refund > remaining_refundable:
        net_refund = _q(remaining_refundable)
        citations.append("POL-01 §3.1")

    # 10. Refund method: Clearance / Final-sale conflict (POL-08 §1.1 vs POL-01 §1.1 vs POL-05 §1.1)
    refund_type = payload.requested_refund_type or "ORIGINAL_PAYMENT"
    decision = "ELIGIBLE"
    if order.is_final_sale and not is_defective and not is_eu_uk_statutory:
        refund_type = "STORE_CREDIT"
        decision = "ELIGIBLE_STORE_CREDIT_ONLY"
        citations.extend(["POL-08 §1.1", "POL-01 §1.1"])
        conflicts.append("POL-08 §1.1 restricts final-sale/clearance SKUs to STORE_CREDIT only, conflicting with POL-01 §1.1 general original-payment rule.")
    elif order.is_final_sale and is_eu_uk_statutory:
        refund_type = "ORIGINAL_PAYMENT"
        citations.extend(["POL-05 §1.1", "POL-05 §4.1", "POL-08 §1.1"])
        conflicts.append("POL-05 §1.1 (EU/UK statutory 14-day withdrawal) overrides POL-08 §1.1 final-sale store-credit-only restriction.")

    # Gift card portion strictly back to store credit (POL-08 §3.1)
    gc_credit_portion = _q(min(gc_paid, net_refund)) if gc_paid > ZERO else ZERO
    if gc_credit_portion > ZERO:
        citations.append("POL-08 §3.1")

    # 11. Reason code
    if is_lost:
        reason_code = "LOST_IN_TRANSIT"
    elif is_damaged_72h:
        reason_code = "DAMAGED_IN_TRANSIT"
    elif is_pre_dispatch:
        reason_code = "PRE_DISPATCH_CANCEL"
    elif is_in_transit:
        reason_code = "IN_TRANSIT_INTERCEPTION"
    elif is_defective:
        reason_code = "DEFECTIVE_ITEM"
    elif is_eu_uk_statutory:
        reason_code = "EU_UK_WITHDRAWAL"
    elif order.is_final_sale:
        reason_code = "FINAL_SALE_STORE_CREDIT"
    elif order.order_status == "PARTIALLY_REFUNDED":
        reason_code = "PARTIAL_RETURN"
    elif restocking_rate > ZERO:
        reason_code = "OPENED_AFTER_14D_RESTOCKING"
    else:
        reason_code = "STANDARD_RETURN"

    # 12. Fraud, velocity & POL-10 approval threshold checks
    requires_escalation = False
    requires_manager_note = False
    escalation_queue: str | None = None

    if net_refund > HIGH_VALUE_THRESHOLD:
        requires_escalation = True
        escalation_queue = "FRAUD_SENIOR_OPS"
        escalation_reasons.append(f"Refund amount ${net_refund:.2f} exceeds $500.00 high-value threshold [POL-06 §1.1].")
        citations.extend(["POL-06 §1.1", "POL-06 §4.1"])
        if region == "IN":
            citations.append("POL-05 §2.1")
            escalation_reasons.append("India refund above INR 40,000 ($500.00 equivalent) requires GST credit note & Finance sign-off [POL-05 §2.1].")

    if order.account_refunds_last_30d >= 3:
        requires_escalation = True
        escalation_queue = "FRAUD_SENIOR_OPS"
        escalation_reasons.append(f"Account has {order.account_refunds_last_30d} completed refunds in trailing 30 days (velocity limit: 3) [POL-06 §2.1].")
        citations.extend(["POL-06 §2.1", "POL-06 §4.1"])

    if not requires_escalation and tier != "ENTERPRISE" and net_refund > STANDARD_APPROVAL_THRESHOLD:
        requires_manager_note = True
        citations.extend(["POL-10 §1.3", "POL-01 §3.2"])
        conflicts.append("POL-10 §1.3 lowers the non-Enterprise fast-track approval threshold from $250.00 (POL-01 §3.2) to $150.00.")

    if region == "IN" and not requires_escalation:
        citations.append("POL-05 §2.1")

    if requires_escalation:
        decision = "ESCALATE"

    # Build exact, auditable explanation grounded exclusively in Decimal outputs & citations
    pct_str = f"{(restocking_rate * 100):.0f}"
    parts = [
        f"Order `{order.order_id}` ({tier} tier, {region}, condition `{condition}`, {days_elapsed} days elapsed vs {applicable_window}-day window): **{decision}**.",
        f"Deterministic breakdown: subtotal `${sub_base:.2f}` − restocking fee ({pct_str}%) `${restocking_fee:.2f}` + tax `${tax_refund:.2f}` + shipping `${shipping_refund:.2f}`",
    ]
    if interception_fee > ZERO:
        parts[-1] += f" − interception fee `${interception_fee:.2f}`"
    if return_label_fee > ZERO:
        parts[-1] += f" − return label fee `${return_label_fee:.2f}`"
    parts[-1] += f" = **net refund `${net_refund:.2f}`** via `{refund_type}`."
    if gc_credit_portion > ZERO:
        parts.append(f"Gift card portion `${gc_credit_portion:.2f}` must return strictly to `STORE_CREDIT` [POL-08 §3.1].")
    if requires_manager_note:
        parts.append("Requires secondary manager note prior to execution because amount exceeds $150.00 for a non-Enterprise account [POL-10 §1.3].")
    if escalation_reasons:
        parts.append("Escalation required: " + " ".join(escalation_reasons))
    if conflicts:
        parts.append("Conflict resolution: " + " | ".join(conflicts))

    return EligibilityOutput(
        order_id=order.order_id,
        eligible=(decision in ("ELIGIBLE", "ELIGIBLE_STORE_CREDIT_ONLY")),
        decision=decision,  # type: ignore[arg-type]
        recommended_refund_type=refund_type,
        reason_code=reason_code,
        as_of_date=ref_today.isoformat(),
        order_date=order_dt.isoformat(),
        reference_date=anchor_dt.isoformat(),
        days_elapsed=days_elapsed,
        applicable_window_days=applicable_window,
        holiday_addendum_applied=holiday_applied,
        tier=tier,
        region=region,
        item_condition=condition,
        subtotal_base_usd=f"{sub_base:.2f}",
        restocking_fee_rate_pct=pct_str,
        restocking_fee_usd=f"{restocking_fee:.2f}",
        tax_refund_usd=f"{tax_refund:.2f}",
        shipping_refund_usd=f"{shipping_refund:.2f}",
        interception_fee_usd=f"{interception_fee:.2f}",
        return_label_fee_usd=f"{return_label_fee:.2f}",
        gift_card_credit_portion_usd=f"{gc_credit_portion:.2f}",
        net_refund_usd=f"{net_refund:.2f}",
        already_refunded_usd=f"{_q(already_refunded):.2f}",
        remaining_refundable_usd=f"{_q(remaining_refundable):.2f}",
        requires_human_approval=True,
        requires_manager_note=requires_manager_note,
        requires_escalation=requires_escalation,
        escalation_queue=escalation_queue,
        escalation_reasons=escalation_reasons,
        policy_conflicts_resolved=conflicts,
        citations=sorted(set(citations)),
        explanation=" ".join(parts),
    )
