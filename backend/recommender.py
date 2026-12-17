from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any


FIELDS = (
    "scheme_id", "scheme_name", "government_department", "category", "description",
    "eligibility_criteria", "minimum_age", "maximum_age", "gender_eligibility",
    "income_limit", "state_eligibility", "education_requirement", "occupation_requirement",
    "benefits", "application_process", "official_website", "required_documents",
    "verification_status", "source_note",
)

PROFILE_LIMITS = {
    "age": (0, 120),
    "annual_income": (0, 1_000_000_000),
}


def load_schemes(csv_path: str | Path) -> list[dict[str, str]]:
    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        columns = reader.fieldnames or []
        if len(set(columns)) != len(columns):
            raise ValueError("Scheme CSV contains duplicate column names.")
        missing = set(FIELDS) - set(columns)
        if missing:
            raise ValueError(f"Scheme data is missing columns: {', '.join(sorted(missing))}")
        rows = []
        ids = set()
        for number, row in enumerate(reader, start=2):
            if None in row or any(row.get(field) is None for field in FIELDS):
                raise ValueError(f"Malformed scheme CSV row {number}.")
            item = {field: (row[field] or "").strip() for field in FIELDS}
            if not item["scheme_id"] or not item["scheme_name"] or not item["category"]:
                raise ValueError(f"Scheme CSV row {number} is missing a required identifier, name or category.")
            if item["scheme_id"] in ids:
                raise ValueError(f"Duplicate scheme ID at CSV row {number}.")
            ids.add(item["scheme_id"])
            rows.append(item)
        if not rows:
            raise ValueError("Scheme catalogue is empty.")
        return rows


def _unknown(value: Any) -> bool:
    return value is None or str(value).strip().casefold() in {
        "", "unknown", "unknown - verify", "not catalogued", "not applicable", "n/a"
    }


def _number(value: Any) -> float | None:
    if _unknown(value):
        return None
    found = re.search(r"\d[\d,]*(?:\.\d+)?", str(value))
    return float(found.group(0).replace(",", "")) if found else None


def normalise_profile(profile: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "interests", "age", "state", "gender", "annual_income", "education",
        "employment_status", "occupation", "category",
    }
    unknown_keys = set(profile) - allowed
    if unknown_keys:
        raise ValueError(f"Unsupported profile field: {sorted(unknown_keys)[0]}")
    clean: dict[str, Any] = {}
    for key, value in profile.items():
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        if isinstance(value, bool):
            raise ValueError(f"{key.replace('_', ' ').title()} must not be a boolean.")
        if key == "interests":
            if isinstance(value, list):
                if len(value) > 20 or any(
                    not isinstance(term, str) or not term.strip() or len(term) > 120 for term in value
                ):
                    raise ValueError("Interests must contain at most 20 non-empty text items up to 120 characters.")
                clean[key] = [term.strip() for term in value]
            elif isinstance(value, str) and len(value) <= 120:
                clean[key] = value.strip()
            else:
                raise ValueError("Interests must be text or a list of text items.")
        elif key in PROFILE_LIMITS:
            if not isinstance(value, (int, float, str)):
                raise ValueError(f"{key.replace('_', ' ').title()} must be a number.")
            clean[key] = value
        else:
            if not isinstance(value, str) or len(value) > 120:
                raise ValueError(f"{key.replace('_', ' ').title()} must be text up to 120 characters.")
            clean[key] = value.strip()
    for key, (minimum, maximum) in PROFILE_LIMITS.items():
        if key in clean:
            try:
                value = float(clean[key])
            except (TypeError, ValueError) as error:
                raise ValueError(f"{key.replace('_', ' ').title()} must be a number.") from error
            if not minimum <= value <= maximum:
                raise ValueError(f"{key.replace('_', ' ').title()} must be between {minimum:,} and {maximum:,}.")
            clean[key] = value
    for key, value in clean.items():
        if not isinstance(value, (str, int, float, list)):
            raise ValueError(f"{key.replace('_', ' ').title()} has an invalid value.")
        if isinstance(value, str) and len(value) > 120:
            raise ValueError(f"{key.replace('_', ' ').title()} must be 120 characters or fewer.")
    return clean


def _matches_text(user_value: Any, scheme_value: str) -> bool | None:
    if _unknown(scheme_value) or not user_value:
        return None
    value = str(user_value).casefold().strip()
    rule = scheme_value.casefold().strip()
    if rule in {"all india", "all states", "all genders", "any", "open to all"}:
        return True
    terms = value.split()
    if not terms:
        return None
    pattern_terms = [re.escape(term) for term in terms]
    pattern_terms[-1] += "s?"
    pattern = r"[\s-]+".join(pattern_terms)
    expression = re.compile(rf"(?<![\w]){pattern}(?![\w])")
    matches = list(expression.finditer(rule))
    if not matches:
        return False
    for match in matches:
        prefix = rule[max(0, match.start() - 48):match.start()]
        negated = re.search(r"(?:\b(?:not|except|excluding)\s+(?:(?:the|state\s+of)\s+)*|non-)$", prefix)
        if not negated:
            return True
    return False


def _matches_gender(user_value: Any, scheme_value: str) -> bool | None:
    if _unknown(scheme_value) or not user_value:
        return None
    value = re.sub(r"[^a-z]", "", str(user_value).casefold())
    aliases = {
        "woman": {"woman", "women", "female"},
        "women": {"woman", "women", "female"},
        "female": {"woman", "women", "female"},
        "man": {"man", "men", "male"},
        "men": {"man", "men", "male"},
        "male": {"man", "men", "male"},
    }
    candidates = aliases.get(value, {str(user_value).casefold().strip()})
    matches = [_matches_text(candidate, scheme_value) for candidate in candidates]
    if any(match is True for match in matches):
        return True
    if all(match is False for match in matches):
        return False
    return None
def _matches_category(user_value: Any, criteria: str) -> bool | None:
    if _unknown(criteria) or not user_value:
        return None
    labels = {
        label for label in ("SC", "ST", "OBC", "EBC", "EWS", "General", "Minority")
        if re.search(rf"\b{re.escape(label)}\b", criteria, re.IGNORECASE)
    }
    if not labels:
        return None
    return str(user_value).casefold() in {label.casefold() for label in labels}


def _score_one(scheme: dict[str, str], profile: dict[str, Any]) -> dict[str, Any] | None:
    points = 0
    reasons: list[str] = []
    unresolved: list[str] = []

    interests = profile.get("interests", [])
    if isinstance(interests, str):
        interests = [part.strip() for part in re.split(r"[,;]", interests) if part.strip()]
    interest_terms = [term.strip().casefold() for term in interests if term.strip()]
    category = scheme["category"].casefold()
    name = scheme["scheme_name"].casefold()
    if any(term in category or category in term or term in name for term in interest_terms):
        points += 6
        reasons.append(f"Matches your interest in {scheme['category'].lower()}.")

    age = profile.get("age")
    if age is not None:
        minimum, maximum = _number(scheme["minimum_age"]), _number(scheme["maximum_age"])
        if minimum is not None and age < minimum or maximum is not None and age > maximum:
            return None
        if minimum is not None or maximum is not None:
            points += 2
            reasons.append("Your age is within the listed age range.")
        else:
            unresolved.append("Age criteria are not catalogued.")

    income = profile.get("annual_income")
    if income is not None:
        limit = _number(scheme["income_limit"])
        if limit is not None and income > limit:
            return None
        if limit is not None:
            points += 2
            reasons.append("Your stated income is within the listed limit.")
        else:
            unresolved.append("Income criteria are not catalogued.")

    for profile_key, scheme_key, label, weight in (
        ("state", "state_eligibility", "State", 3),
        ("gender", "gender_eligibility", "Gender", 1),
        ("education", "education_requirement", "Education", 1),
        ("occupation", "occupation_requirement", "Occupation", 2),
    ):
        user_value = profile.get(profile_key)
        if profile_key == "occupation" and not user_value:
            user_value = profile.get("employment_status")
        if not user_value:
            continue
        matcher = _matches_gender if profile_key == "gender" else _matches_text
        match = matcher(user_value, scheme[scheme_key])
        if match is False:
            return None
        if match is True:
            points += weight
            reasons.append(f"{label} information is consistent with the listed criteria.")
        else:
            unresolved.append(f"{label} criteria are not catalogued.")

    category_match = _matches_category(profile.get("category"), scheme["eligibility_criteria"])
    if category_match is False:
        return None
    if category_match is True:
        points += 1
        reasons.append("Your social category is listed in the eligibility criteria.")
    elif profile.get("category"):
        unresolved.append("Social category criteria are not catalogued.")

    if not reasons:
        reasons.append("Shown as a candidate because no listed rule conflicts with the information provided.")
    score = min(100, 25 + points * 8)
    return {
        **scheme,
        "relevance_score": score,
        "recommendation_reasons": reasons,
        "verification_notes": list(dict.fromkeys(unresolved)),
        "eligibility_status": "Needs verification" if unresolved else "No listed conflicts",
    }


def recommend_schemes(schemes: list[dict[str, str]], profile: dict[str, Any], limit: int = 12) -> list[dict[str, Any]]:
    clean = normalise_profile(profile)
    ranked = [result for scheme in schemes if (result := _score_one(scheme, clean)) is not None]
    ranked.sort(key=lambda result: (result["relevance_score"], result["scheme_name"].casefold()), reverse=True)
    return ranked[:max(1, min(int(limit), 50))]