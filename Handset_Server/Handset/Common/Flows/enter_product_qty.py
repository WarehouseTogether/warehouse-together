from decimal import Decimal, InvalidOperation

import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, get_product, list_product_uoms


def _format_decimal(value):
    normalized = value.normalize()
    if normalized == normalized.to_integral_value():
        return str(int(normalized))
    return format(normalized, "f").rstrip("0").rstrip(".")


def _input_suffix_for_uom(uom):
    uom_name = str(uom.get("uom_name") or "").strip()
    uom_code = str(uom.get("uom_code") or "").strip()
    return uom_name or uom_code


def _coerce_uom_rows(product, rows):
    product_id = str(product.get("id") or "").strip()
    base_uom_code = str(product.get("base_uom_code") or "EA").strip().upper()
    product_rows = []

    for row in rows or []:
        if not isinstance(row, dict):
            continue
        uom_code = str(row.get("uom_code") or "").strip().upper()
        conversion_factor = row.get("conversion_factor")
        if not uom_code or conversion_factor in (None, ""):
            continue
        try:
            factor = Decimal(str(conversion_factor))
        except InvalidOperation:
            continue
        if factor <= 0:
            continue
        product_rows.append(
            {
                "product_id": product_id,
                "uom_code": uom_code,
                "uom_name": row.get("uom_name") or uom_code,
                "conversion_factor": factor,
            }
        )

    if not any(row["uom_code"] == base_uom_code for row in product_rows):
        product_rows.insert(
            0,
            {
                "product_id": product_id,
                "uom_code": base_uom_code,
                "uom_name": base_uom_code,
                "conversion_factor": Decimal("1"),
            },
        )

    product_rows.sort(key=lambda row: (row["uom_code"] != base_uom_code, row["uom_code"]))
    return product_rows


async def call(client, user=None, **kwargs):
    return await run(client, user=user, **kwargs)


async def run(
    client,
    user=None,
    *,
    product_id,
    prompt="Enter quantity",
    allow_back=True,
    back_option="back",
    change_uom_option="Change UOM",
    initial_uom_code=None,
    initial_uom_field="default_uom",
    allow_zero=False,
    session=None,
    headers=None,
):
    product_id = str(product_id or "").strip()
    if not product_id:
        raise ValueError("product_id is required")

    own_session = session is None
    if own_session:
        session = handset_session()

    headers = headers or build_headers(client)

    try:
        product, product_error = await get_product(session, headers, product_id)
        if product is None:
            return {"status": "error", "outputs": {}, "message": product_error or "Product not found"}

        uom_rows, uom_error = await list_product_uoms(session, headers, product_id)
        if uom_error and not uom_rows:
            return {"status": "error", "outputs": {}, "message": uom_error}

        uoms = _coerce_uom_rows(product, uom_rows)
        start_uom = str(
            initial_uom_code
            or product.get(initial_uom_field)
            or product.get("default_uom")
            or product.get("base_uom_code")
            or "EA"
        ).strip().upper()
        current_index = 0
        for index, row in enumerate(uoms):
            if row["uom_code"] == start_uom:
                current_index = index
                break

        description = str(product.get("description") or "").strip()

        while True:
            current_uom = uoms[current_index]
            prompt_text = f"{prompt}\n{product_id}"
            if description:
                prompt_text += f"\n{description}"

            options = [change_uom_option]
            if allow_back:
                options.insert(0, back_option)

            response = await client.handset_input(
                prompt_text,
                type="input",
                options=options,
                input_suffix=_input_suffix_for_uom(current_uom),
                input_type="number",
                input_mode="decimal",
            )
            response_text = str(response or "").strip()
            response_key = response_text.lower()

            if allow_back and response_key == str(back_option).lower():
                return {"status": "cancel", "outputs": {}}
            if response_key == str(change_uom_option).lower():
                if len(uoms) <= 1:
                    await client.alert("No UOM's configured.")
                    continue
                current_index = (current_index + 1) % len(uoms)
                continue
            if not response_text:
                await client.alert("Quantity cannot be blank.")
                continue

            try:
                entered_qty = Decimal(response_text)
            except InvalidOperation:
                await client.alert("Enter a valid quantity.")
                continue

            if entered_qty < 0 or (entered_qty == 0 and not allow_zero):
                if allow_zero:
                    await client.alert("Quantity cannot be negative.")
                else:
                    await client.alert("Quantity must be greater than zero.")
                continue

            base_qty = entered_qty * current_uom["conversion_factor"]
            if base_qty != base_qty.to_integral_value():
                await client.alert(
                    "This quantity cannot be represented in the base unit exactly. "
                    "Choose another quantity or UOM."
                )
                continue

            return {
                "status": "ok",
                "outputs": {
                    "product": product,
                    "product_id": product_id,
                    "entered_qty": _format_decimal(entered_qty),
                    "entered_uom_code": current_uom["uom_code"],
                    "entered_uom_name": current_uom["uom_name"],
                    "base_qty": int(base_qty),
                },
            }
    finally:
        if own_session:
            await session.close()
