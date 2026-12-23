from typing import List, Optional

from sqlalchemy.orm import Session

from Web.models import ReasonCode, ReasonCodeType, ReasonCodeTypeLink


# Reason code types currently enforced in application code (see validate_active_reason_code callers).
REASON_CODE_TYPE_ADJUSTMENT_POSITIVE = "ADJUSTMENT_POSITIVE"
REASON_CODE_TYPE_ADJUSTMENT_NEGATIVE = "ADJUSTMENT_NEGATIVE"
REASON_CODE_TYPE_LOCATION_LOCK = "LOCATION_LOCK"
REASON_CODE_TYPE_SHORT_PICK = "SHORT_PICK"


def normalize_reason_code(reason_code: Optional[object]) -> Optional[str]:
    if reason_code is None:
        return None
    normalized = str(reason_code).strip()
    return normalized.upper() if normalized else None


def normalize_reason_code_type(type_code: Optional[object]) -> Optional[str]:
    if type_code is None:
        return None
    normalized = str(type_code).strip()
    if not normalized:
        return None
    return normalized.upper()


def validate_active_reason_code(
    session: Session,
    reason_code: Optional[object],
    *,
    type_code: Optional[object] = None,
    required: bool = True,
) -> Optional[str]:
    normalized_reason_code = normalize_reason_code(reason_code)
    if normalized_reason_code is None:
        if required:
            raise ValueError("reason_code is required")
        return None

    normalized_type_code = normalize_reason_code_type(type_code)
    query = session.query(ReasonCode.code).filter(
        ReasonCode.code == normalized_reason_code,
        ReasonCode.active == True,
    )

    if normalized_type_code is not None:
        query = (
            query.join(
                ReasonCodeTypeLink,
                ReasonCodeTypeLink.reason_code == ReasonCode.code,
            )
            .join(
                ReasonCodeType,
                ReasonCodeType.code == ReasonCodeTypeLink.type_code,
            )
            .filter(
                ReasonCodeTypeLink.type_code == normalized_type_code,
                ReasonCodeTypeLink.active == True,
                ReasonCodeType.active == True,
            )
        )

    exists = query.scalar()
    if exists is None:
        if normalized_type_code is None:
            raise ValueError(f"Reason code '{normalized_reason_code}' is not active or does not exist")
        raise ValueError(
            f"Reason code '{normalized_reason_code}' is not active for type '{normalized_type_code}'"
        )
    return normalized_reason_code


def list_reason_codes(
    session: Session,
    *,
    active: Optional[bool] = None,
    type_code: Optional[object] = None,
) -> List[ReasonCode]:
    normalized_type_code = normalize_reason_code_type(type_code)
    query = session.query(ReasonCode)

    if active is not None:
        query = query.filter(ReasonCode.active == active)

    if normalized_type_code is not None:
        query = (
            query.join(
                ReasonCodeTypeLink,
                ReasonCodeTypeLink.reason_code == ReasonCode.code,
            )
            .join(
                ReasonCodeType,
                ReasonCodeType.code == ReasonCodeTypeLink.type_code,
            )
            .filter(
                ReasonCodeTypeLink.type_code == normalized_type_code,
                ReasonCodeTypeLink.active == True,
                ReasonCodeType.active == True,
            )
        )

    return query.order_by(ReasonCode.code.asc()).distinct().all()
