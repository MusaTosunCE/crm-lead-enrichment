"""B2B CRM lead normalization, firmographic enrichment, and deterministic ICP scoring."""

from __future__ import annotations

import re
from typing import Any, Callable

_EMAIL_RE = re.compile(r"^[^@\s]+@([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})$")
_FREE_EMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "yahoo.com",
        "hotmail.com",
        "outlook.com",
        "icloud.com",
        "proton.me",
    }
)
_DECISION_MAKER_KEYWORDS = ("cto", "vp", "director", "head", "founder", "chief", "ceo", "coo")
_HIGH_INTENT_SIGNALS = frozenset({"requested_api_demo", "pricing_inquiry", "enterprise_quote"})


def normalize_email_and_domain(raw_email: str, explicit_domain: str = "") -> tuple[str, str, bool]:
    """Validate email syntax, extract domain, and flag corporate vs. free-mail domains."""
    cleaned_email = str(raw_email or "").strip().lower()
    match = _EMAIL_RE.match(cleaned_email)
    if not match:
        raise ValueError(f"Malformed email address: {raw_email!r}")

    email_domain = match.group(1).lower()
    domain = str(explicit_domain or email_domain).strip().lower()
    is_corporate = email_domain not in _FREE_EMAIL_DOMAINS
    return cleaned_email, domain, is_corporate


def _default_firmographic_lookup(domain: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Deterministic local enrichment fallback using domain & provided firmographics."""
    raw_employees = payload.get("employees", 0)
    try:
        employees = max(0, int(raw_employees)) if raw_employees != "" else 0
    except (TypeError, ValueError):
        employees = 0

    if employees >= 200:
        segment = "enterprise"
    elif employees >= 50:
        segment = "mid_market"
    elif employees >= 10:
        segment = "smb"
    else:
        segment = "micro"

    return {
        "domain": domain,
        "company": str(payload.get("company") or domain.split(".")[0].title()).strip(),
        "employees": employees,
        "segment": segment,
        "industry": str(payload.get("industry") or "B2B Software & Operations"),
    }


def score_icp(
    *,
    is_corporate: bool,
    role: str,
    employees: int,
    intent_signal: str,
) -> tuple[int, str, list[str]]:
    """Compute a transparent 0-100 ICP score and routing tier."""
    score = 0
    reasons: list[str] = []

    if is_corporate:
        score += 30
        reasons.append("corporate_domain (+30)")
    else:
        reasons.append("free_email_domain (+0)")

    role_lower = str(role or "").lower()
    if any(kw in role_lower for kw in _DECISION_MAKER_KEYWORDS):
        score += 25
        reasons.append("decision_maker_role (+25)")

    if employees >= 200:
        score += 25
        reasons.append("enterprise_headcount (+25)")
    elif employees >= 50:
        score += 18
        reasons.append("mid_market_headcount (+18)")
    elif employees >= 15:
        score += 8
        reasons.append("smb_headcount (+8)")

    intent_norm = str(intent_signal or "").strip().lower()
    if intent_norm in _HIGH_INTENT_SIGNALS:
        score += 20
        reasons.append(f"high_intent:{intent_norm} (+20)")
    elif intent_norm:
        score += 5
        reasons.append(f"low_intent:{intent_norm} (+5)")

    score = min(100, score)
    if score >= 75:
        tier = "HOT_SALES_ALERT"
    elif score >= 45:
        tier = "WARM_NURTURE"
    else:
        tier = "DISQUALIFIED"
    return score, tier, reasons


def enrich_and_score_lead(
    payload: dict[str, Any],
    *,
    provider: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Normalize lead email, enrich company attributes, and calculate ICP tier."""
    email, domain, is_corporate = normalize_email_and_domain(
        str(payload.get("source_email", "")),
        str(payload.get("company_domain", "")),
    )

    firmographics = (
        provider(domain, payload)
        if provider is not None
        else _default_firmographic_lookup(domain, payload)
    )
    employees = int(firmographics.get("employees", 0))
    role = str(payload.get("role") or "Unknown")
    intent_signal = str(payload.get("intent_signal") or "")

    icp_score, routing_tier, reasons = score_icp(
        is_corporate=is_corporate,
        role=role,
        employees=employees,
        intent_signal=intent_signal,
    )

    return {
        "normalized_email": email,
        "domain": domain,
        "is_corporate_email": is_corporate,
        "full_name": str(payload.get("full_name") or "").strip(),
        "role": role,
        "company": str(firmographics.get("company") or ""),
        "employees": employees,
        "segment": str(firmographics.get("segment") or "unknown"),
        "industry": str(firmographics.get("industry") or ""),
        "icp_score": icp_score,
        "routing_tier": routing_tier,
        "notify_sales": routing_tier == "HOT_SALES_ALERT",
        "crm_target": str(payload.get("crm_target") or "hubspot").lower(),
        "score_reasons": reasons,
    }
