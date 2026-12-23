from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, Optional

import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, get_product


SKIP_OPTION = "skip"


def _normalize_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_date_text(value: Any) -> Optional[str]:
    text = _normalize_text(value)
    if text is None:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise ValueError("Enter a valid date in YYYY-MM-DD format.") from exc


def _normalize_number_text(value: Any) -> Optional[str]:
    text = _normalize_text(value)
    if text is None:
        return None
    try:
        Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Enter a valid number.") from exc
    return text


def _coerce_traceability(product: Dict[str, Any]) -> Dict[str, Any]:
    traceability = product.get("traceability") if isinstance(product, dict) else None
    if isinstance(traceability, dict):
        return {
            "lot_tracked": bool(traceability.get("lot_tracked", False)),
            "expiry_tracked": bool(traceability.get("expiry_tracked", False)),
            "minimum_life_on_receipt": traceability.get("minimum_life_on_receipt"),
            "lot_attributes": list(traceability.get("lot_attributes") or []),
        }

    return {
        "lot_tracked": bool(product.get("lot_tracked", False)),
        "expiry_tracked": bool(product.get("expiry_tracked", False)),
        "minimum_life_on_receipt": product.get("minimum_life_on_receipt"),
        "lot_attributes": [],
    }


def _format_product_prompt(product: Dict[str, Any]) -> str:
    product_id = str(product.get("id") or "").strip()
    description = str(product.get("description") or "").strip()
    if description:
        return f"{product_id} - {description}"
    return product_id or "Unknown Product"


def _iter_receipt_attributes(traceability: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    rows = list(traceability.get("lot_attributes") or [])
    rows.sort(
        key=lambda row: (
            int(row.get("display_order", 0) or 0),
            str(row.get("name") or row.get("id") or ""),
        )
    )
    for row in rows:
        if bool(row.get("capture_on_receipt", False)) or bool(row.get("required_on_receipt", False)):
            yield row


async def _prompt_input_value(
    client,
    *,
    prompt: str,
    required: bool,
    allow_back: bool,
    back_option: str,
    validator,
):
    options = [back_option] if allow_back else None

    while True:
        response = await client.handset_input(prompt, type="input", options=options)
        response_text = str(response or "").strip()

        if allow_back and response_text.lower() == str(back_option).lower():
            return {"status": "cancel", "value": None}

        if not response_text:
            if required:
                await client.alert("This field is required.")
                continue
            return {"status": "ok", "value": None}

        try:
            return {"status": "ok", "value": validator(response_text)}
        except ValueError as exc:
            await client.alert(str(exc))


def _select_options(attribute: Dict[str, Any]) -> list[str]:
    config = attribute.get("config") or {}
    raw_options = config.get("allowed_values") or config.get("options") or config.get("choices") or []
    options: list[str] = []
    for option in raw_options:
        text = _normalize_text(option)
        if text is not None:
            options.append(text)
    return options


async def _prompt_attribute_value(
    client,
    *,
    product: Dict[str, Any],
    attribute: Dict[str, Any],
    allow_back: bool,
    back_option: str,
):
    attribute_id = str(attribute.get("id") or "").strip()
    label = str(attribute.get("name") or attribute_id or "Attribute").strip()
    required = bool(attribute.get("required_on_receipt", False))
    product_label = _format_product_prompt(product)
    data_type = str(attribute.get("data_type") or "text").strip().lower()

    if data_type == "boolean":
        options = ["yes", "no"]
        if not required:
            options.append(SKIP_OPTION)
        if allow_back:
            options.append(back_option)
        while True:
            response = await client.handset_input(
                f"{label}\nProduct: {product_label}",
                type="select",
                options=options,
            )
            selected = str(response or "").strip().lower()
            if allow_back and selected == str(back_option).lower():
                return {"status": "cancel", "value": None}
            if not required and selected == SKIP_OPTION:
                return {"status": "ok", "value": None}
            if selected == "yes":
                return {"status": "ok", "value": True}
            if selected == "no":
                return {"status": "ok", "value": False}
            await client.alert("Choose yes or no.")

    if data_type == "select":
        options = _select_options(attribute)
        if options:
            if not required:
                options.append(SKIP_OPTION)
            if allow_back:
                options.append(back_option)
            while True:
                response = await client.handset_input(
                    f"{label}\nProduct: {product_label}",
                    type="select",
                    options=options,
                )
                selected = str(response or "").strip()
                lowered = selected.lower()
                if allow_back and lowered == str(back_option).lower():
                    return {"status": "cancel", "value": None}
                if not required and lowered == SKIP_OPTION:
                    return {"status": "ok", "value": None}
                if selected in options:
                    return {"status": "ok", "value": selected}
                await client.alert("Choose one of the listed options.")

    prompt = f"{label}\nProduct: {product_label}"
    if data_type == "date":
        if required:
            prompt += "\nEnter date (YYYY-MM-DD)"
        else:
            prompt += "\nEnter date (YYYY-MM-DD) or leave blank to skip"
        return await _prompt_input_value(
            client,
            prompt=prompt,
            required=required,
            allow_back=allow_back,
            back_option=back_option,
            validator=_normalize_date_text,
        )

    if data_type == "number":
        if required:
            prompt += "\nEnter number"
        else:
            prompt += "\nEnter number or leave blank to skip"
        return await _prompt_input_value(
            client,
            prompt=prompt,
            required=required,
            allow_back=allow_back,
            back_option=back_option,
            validator=_normalize_number_text,
        )

    if required:
        prompt += "\nEnter value"
    else:
        prompt += "\nEnter value or leave blank to skip"
    return await _prompt_input_value(
        client,
        prompt=prompt,
        required=required,
        allow_back=allow_back,
        back_option=back_option,
        validator=lambda value: _normalize_text(value),
    )


async def call(client, user=None, **kwargs):
    return await run(client, user=user, **kwargs)


async def run(
    client,
    user=None,
    *,
    product: Optional[Dict[str, Any]] = None,
    product_id: Optional[str] = None,
    allow_back: bool = True,
    back_option: str = "back",
    session=None,
    headers=None,
):
    own_session = session is None
    if own_session:
        session = handset_session()

    headers = headers or build_headers(client)

    try:
        working_product = product
        if working_product is None:
            resolved_product_id = _normalize_text(product_id)
            if resolved_product_id is None:
                raise ValueError("product or product_id is required")
            working_product, error = await get_product(session, headers, resolved_product_id)
            if working_product is None:
                return {"status": "error", "outputs": {}, "message": error or "Product not found"}

        traceability = _coerce_traceability(working_product)
        lot_tracked = bool(traceability.get("lot_tracked", False))
        expiry_tracked = bool(traceability.get("expiry_tracked", False))
        lot_attributes = list(_iter_receipt_attributes(traceability))

        if not lot_tracked and not expiry_tracked and not lot_attributes:
            return {
                "status": "ok",
                "outputs": {
                    "product": working_product,
                    "expiry_date": None,
                    "lot": None,
                },
            }

        product_label = _format_product_prompt(working_product)
        captured_lot_attributes: Dict[str, Any] = {}
        expiry_date = None
        lot_code = None

        if lot_tracked:
            lot_prompt = f"Scan or Enter Lot Code\nProduct: {product_label}"
            lot_result = await _prompt_input_value(
                client,
                prompt=lot_prompt,
                required=True,
                allow_back=allow_back,
                back_option=back_option,
                validator=lambda value: _normalize_text(value),
            )
            if lot_result["status"] == "cancel":
                return {"status": "cancel", "outputs": {}}
            lot_code = lot_result["value"]

        if expiry_tracked:
            minimum_life = traceability.get("minimum_life_on_receipt")
            expiry_prompt = f"Enter Expiry Date\nProduct: {product_label}\nFormat: YYYY-MM-DD"
            if minimum_life is not None:
                expiry_prompt += f"\nMinimum life on receipt: {minimum_life} day(s)"

            while True:
                expiry_result = await _prompt_input_value(
                    client,
                    prompt=expiry_prompt,
                    required=True,
                    allow_back=allow_back,
                    back_option=back_option,
                    validator=_normalize_date_text,
                )
                if expiry_result["status"] == "cancel":
                    return {"status": "cancel", "outputs": {}}

                expiry_date = expiry_result["value"]
                if minimum_life is not None and expiry_date is not None:
                    days_remaining = (date.fromisoformat(expiry_date) - datetime.now(timezone.utc).date()).days
                    if days_remaining < int(minimum_life):
                        await client.alert(
                            f"Expiry date does not satisfy minimum life on receipt of {int(minimum_life)} day(s)."
                        )
                        continue
                break

        for attribute in lot_attributes:
            attribute_result = await _prompt_attribute_value(
                client,
                product=working_product,
                attribute=attribute,
                allow_back=allow_back,
                back_option=back_option,
            )
            if attribute_result["status"] == "cancel":
                return {"status": "cancel", "outputs": {}}

            value = attribute_result["value"]
            attribute_id = str(attribute.get("id") or "").strip()
            if attribute_id and value is not None:
                captured_lot_attributes[attribute_id] = value

        lot = None
        if lot_tracked:
            lot = {"lot_code": lot_code}
            if captured_lot_attributes:
                lot["attributes"] = captured_lot_attributes

        return {
            "status": "ok",
            "outputs": {
                "product": working_product,
                "expiry_date": expiry_date,
                "lot": lot,
            },
        }
    finally:
        if own_session:
            await session.close()
