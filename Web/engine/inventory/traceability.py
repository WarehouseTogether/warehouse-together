from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session, joinedload

from Web.models import GroupAttributes, Inventory, InventoryLots
from Web.engine.inventory.locking import lock_lots, refresh_locked


TRACEABILITY_UPDATE_UNSET = object()


def _normalize_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _coerce_date(value: Any, field_name: str) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _normalize_text(value)
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid ISO date (YYYY-MM-DD)") from exc


def _load_group_attribute_rules(session: Session, attribute_group_id: Optional[int]) -> List[GroupAttributes]:
    if not attribute_group_id:
        return []
    return (
        session.query(GroupAttributes)
        .options(joinedload(GroupAttributes.attribute))
        .filter(GroupAttributes.group_id == attribute_group_id)
        .order_by(GroupAttributes.display_order.asc(), GroupAttributes.attribute_id.asc())
        .all()
    )


def validate_product_traceability_configuration(session: Session, product) -> List[GroupAttributes]:
    rules = _load_group_attribute_rules(session, getattr(product, "attribute_group_id", None))

    minimum_life_on_receipt = getattr(product, "minimum_life_on_receipt", None)
    if minimum_life_on_receipt is not None and not bool(getattr(product, "expiry_tracked", False)):
        raise ValueError("Products with minimum_life_on_receipt must also have expiry_tracked enabled")

    if not bool(getattr(product, "lot_tracked", False)) and rules:
        raise ValueError("Products without lot tracking cannot use a non-empty attribute group")

    return rules


def _normalize_boolean(value: Any, attribute_id: str) -> bool:
    if isinstance(value, bool):
        return value
    text = _normalize_text(value)
    if text is None:
        raise ValueError(f"Attribute '{attribute_id}' must be true or false")
    lowered = text.lower()
    if lowered in {"true", "1", "yes", "y"}:
        return True
    if lowered in {"false", "0", "no", "n"}:
        return False
    raise ValueError(f"Attribute '{attribute_id}' must be true or false")


def _normalize_number(value: Any, attribute_id: str) -> int | float:
    if isinstance(value, bool):
        raise ValueError(f"Attribute '{attribute_id}' must be numeric")
    try:
        numeric = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError(f"Attribute '{attribute_id}' must be numeric") from exc
    if numeric == numeric.to_integral_value():
        return int(numeric)
    return float(numeric)


def _validate_allowed_values(attribute, normalized_value: Any) -> None:
    config = getattr(attribute, "config", None) or {}
    allowed_values = (
        config.get("allowed_values")
        or config.get("options")
        or config.get("choices")
    )
    if not allowed_values or normalized_value is None:
        return
    if normalized_value not in allowed_values:
        raise ValueError(
            f"Attribute '{attribute.id}' must be one of: {', '.join(str(value) for value in allowed_values)}"
        )


def _normalize_attribute_value(attribute, value: Any) -> Any:
    if value is None:
        return None

    data_type = str(getattr(attribute, "data_type", "text") or "text").strip().lower()
    if data_type in {"text", "string", "select"}:
        normalized = _normalize_text(value)
        if normalized is None:
            return None
        _validate_allowed_values(attribute, normalized)
        return normalized

    if data_type == "number":
        normalized = _normalize_number(value, attribute.id)
        _validate_allowed_values(attribute, normalized)
        return normalized

    if data_type == "boolean":
        normalized = _normalize_boolean(value, attribute.id)
        _validate_allowed_values(attribute, normalized)
        return normalized

    if data_type == "date":
        normalized = _coerce_date(value, attribute.id)
        iso_value = normalized.isoformat() if normalized else None
        _validate_allowed_values(attribute, iso_value)
        return iso_value

    _validate_allowed_values(attribute, value)
    return value


def normalize_custom_lot_attributes(
    rules: Iterable[GroupAttributes],
    raw_attributes: Optional[Dict[str, Any]],
    *,
    require_required: bool,
) -> Dict[str, Any]:
    if raw_attributes is None:
        raw_attributes = {}
    if not isinstance(raw_attributes, dict):
        raise ValueError("lot.attributes must be an object")

    rules_by_id: Dict[str, GroupAttributes] = {}
    for rule in rules:
        attribute = getattr(rule, "attribute", None)
        if attribute is None:
            raise ValueError(f"Attribute group rule '{rule.attribute_id}' is missing its attribute definition")
        if getattr(attribute, "active", True) is False:
            raise ValueError(f"Attribute '{attribute.id}' is inactive and cannot be captured")
        rules_by_id[str(rule.attribute_id)] = rule

    normalized: Dict[str, Any] = {}
    for raw_key, raw_value in raw_attributes.items():
        attribute_id = _normalize_text(raw_key)
        if attribute_id is None:
            raise ValueError("lot.attributes cannot contain blank attribute IDs")
        rule = rules_by_id.get(attribute_id)
        if rule is None:
            raise ValueError(f"Attribute '{attribute_id}' is not configured for this product")
        normalized_value = _normalize_attribute_value(rule.attribute, raw_value)
        if normalized_value is None:
            continue
        normalized[attribute_id] = normalized_value

    if require_required:
        missing = [
            rule.attribute_id
            for rule in rules_by_id.values()
            if bool(rule.required_on_receipt) and normalized.get(rule.attribute_id) is None
        ]
        if missing:
            raise ValueError(
                "Missing required lot attributes: " + ", ".join(sorted(str(attribute_id) for attribute_id in missing))
            )

    return normalized


def _ensure_required_lot_attributes_present(
    rules: Iterable[GroupAttributes],
    normalized_attributes: Dict[str, Any],
    *,
    existing_attributes: Optional[Dict[str, Any]] = None,
) -> None:
    existing_attributes = existing_attributes or {}
    missing = [
        rule.attribute_id
        for rule in rules
        if bool(rule.required_on_receipt)
        and normalized_attributes.get(rule.attribute_id) is None
        and existing_attributes.get(rule.attribute_id) is None
    ]
    if missing:
        raise ValueError(
            "Missing required lot attributes: " + ", ".join(sorted(str(attribute_id) for attribute_id in missing))
        )


def _validate_minimum_life_on_receipt(product, expiry_date: Optional[date]) -> None:
    if not bool(getattr(product, "expiry_tracked", False)):
        if expiry_date is not None:
            raise ValueError("expiry_date is not tracked for this product")
        return

    if expiry_date is None:
        raise ValueError("expiry_date is required for this product")

    minimum_life_on_receipt = getattr(product, "minimum_life_on_receipt", None)
    if minimum_life_on_receipt is None:
        return

    days_remaining = (expiry_date - datetime.now(timezone.utc).date()).days
    if days_remaining < int(minimum_life_on_receipt):
        raise ValueError(
            f"expiry_date does not satisfy minimum_life_on_receipt of {int(minimum_life_on_receipt)} days"
        )


def _validate_expiry_consistency_for_lot(
    session: Session,
    lot_id: int,
    expiry_date: Optional[date],
) -> None:
    if expiry_date is None:
        return

    existing_dates = [
        row_expiry
        for (row_expiry,) in (
            session.query(Inventory.expiry_date)
            .filter(
                Inventory.lot_id == lot_id,
                Inventory.expiry_date.isnot(None),
            )
            .distinct()
            .all()
        )
        if row_expiry is not None
    ]
    if not existing_dates:
        return

    if any(existing_date != expiry_date for existing_date in existing_dates):
        raise ValueError("Existing inventory for this lot already uses a different expiry_date")


def prepare_receipt_traceability(
    session: Session,
    product,
    *,
    owner_id: str,
    lot: Optional[Dict[str, Any]] = None,
    expiry_date: Any = None,
) -> Dict[str, Any]:
    rules = validate_product_traceability_configuration(session, product)
    normalized_expiry_date = _coerce_date(expiry_date, "expiry_date")
    _validate_minimum_life_on_receipt(product, normalized_expiry_date)

    if not bool(getattr(product, "lot_tracked", False)):
        if lot:
            lot_code = _normalize_text(lot.get("lot_code")) if isinstance(lot, dict) else None
            lot_attributes = lot.get("attributes") if isinstance(lot, dict) else None
            if lot_code or (isinstance(lot_attributes, dict) and lot_attributes):
                raise ValueError("lot data is only allowed for lot-tracked products")
        return {
            "lot": None,
            "lot_attributes": {},
            "expiry_date": normalized_expiry_date,
            "rules": rules,
        }

    if not isinstance(lot, dict):
        raise ValueError("lot is required for lot-tracked products")

    lot_code = _normalize_text(lot.get("lot_code"))
    if lot_code is None:
        raise ValueError("lot.lot_code is required for lot-tracked products")

    lot_row = refresh_locked(
        session.query(InventoryLots)
        .with_for_update()
        .filter(
            InventoryLots.owner_id == owner_id,
            InventoryLots.product_id == product.id,
            InventoryLots.lot_code == lot_code,
        )
    ).first()

    existing_attributes = dict(lot_row.attributes or {}) if lot_row is not None else {}
    normalized_lot_attributes = normalize_custom_lot_attributes(
        rules,
        lot.get("attributes"),
        require_required=False,
    )
    _ensure_required_lot_attributes_present(
        rules,
        normalized_lot_attributes,
        existing_attributes=existing_attributes,
    )

    if lot_row is None:
        lot_row = InventoryLots(
            owner_id=owner_id,
            product_id=product.id,
            lot_code=lot_code,
            attributes=normalized_lot_attributes,
        )
        session.add(lot_row)
        session.flush()
    else:
        existing_attributes = dict(lot_row.attributes or {})
        merged_attributes = dict(existing_attributes)
        changed = False
        for attribute_id, incoming_value in normalized_lot_attributes.items():
            existing_value = merged_attributes.get(attribute_id)
            if existing_value is not None and existing_value != incoming_value:
                raise ValueError(
                    f"Lot '{lot_code}' already exists with a different value for '{attribute_id}'"
                )
            if existing_value is None:
                merged_attributes[attribute_id] = incoming_value
                changed = True
        if changed:
            lot_row.attributes = merged_attributes

    if bool(getattr(product, "expiry_tracked", False)):
        _validate_expiry_consistency_for_lot(session, lot_row.id, normalized_expiry_date)

    return {
        "lot": lot_row,
        "lot_attributes": normalized_lot_attributes,
        "expiry_date": normalized_expiry_date,
        "rules": rules,
    }


def update_inventory_traceability(
    session: Session,
    inventory_row: Inventory,
    *,
    expiry_date: Any = TRACEABILITY_UPDATE_UNSET,
    lot_attributes: Optional[Dict[str, Any]] = None,
) -> None:
    product = getattr(inventory_row, "product", None)
    if product is None:
        raise ValueError("Inventory row is missing its product relationship")

    rules = validate_product_traceability_configuration(session, product)

    # Normally already locked by the public entrypoint. Direct callers may
    # hold stock first: never wait in the reverse order against a lot editor.
    lot_row = None
    if inventory_row.lot_id is not None:
        lot_row = lock_lots(session, [inventory_row.lot_id], nowait=True)[int(inventory_row.lot_id)]

    if expiry_date is not TRACEABILITY_UPDATE_UNSET:
        if not bool(getattr(product, "expiry_tracked", False)):
            raise ValueError("expiry_date cannot be updated for a product that does not track expiry")
        normalized_expiry_date = _coerce_date(expiry_date, "expiry_date")
        if normalized_expiry_date is None:
            raise ValueError("expiry_date cannot be blank for a product that tracks expiry")

        if bool(getattr(product, "lot_tracked", False)) and inventory_row.lot_id is not None:
            rows = (
                session.query(Inventory)
                .with_for_update()
                .filter(Inventory.lot_id == inventory_row.lot_id)
                .order_by(Inventory.id)
                .populate_existing()
                .all()
            )
            for row in rows:
                row.expiry_date = normalized_expiry_date
        else:
            inventory_row.expiry_date = normalized_expiry_date

    if lot_attributes is not None:
        if not bool(getattr(product, "lot_tracked", False)) or inventory_row.lot_id is None:
            raise ValueError("lot_attributes can only be updated for lot-tracked inventory")
        if lot_row is None:
            raise ValueError("Inventory row is missing its lot relationship")

        normalized_updates = normalize_custom_lot_attributes(
            rules,
            lot_attributes,
            require_required=False,
        )
        merged_attributes = dict(lot_row.attributes or {})
        merged_attributes.update(normalized_updates)
        lot_row.attributes = merged_attributes
