"""Small read/choice helpers for handset enquiries and operational utilities."""

from urllib.parse import quote

from Handset.Common.Flows._api import extract_data, response_error
from runtime_config import API_BASE_URL


def path_id(value):
    return quote(str(value).strip(), safe="")


async def read(session, headers, path, params=None, *, missing_ok=False):
    async with session.get(f"{API_BASE_URL}{path}", headers=headers, params=params or {}) as response:
        if missing_ok and response.status == 404:
            return None
        if response.status != 200:
            raise ValueError(await response_error(response))
        return await response.json()


async def read_all(session, headers, path, params=None):
    rows = []
    page = 1
    while True:
        payload = await read(session, headers, path, {
            **(params or {}), "page[number]": page, "page[size]": 100,
        })
        batch = extract_data(payload)
        if not isinstance(batch, list):
            raise ValueError("The list could not be loaded. Please try again.")
        rows.extend(batch)
        total_pages = payload.get("meta", {}).get("page", {}).get("total_pages", 1)
        if page >= total_pages:
            return rows
        if not batch:
            raise ValueError("The list changed while loading. Please try again.")
        page += 1


async def choose(client, prompt, rows, label):
    """Keep long choices usable without hiding matches or merging duplicate labels."""
    page = 0
    while rows:
        choices = {f"{i + 1}. {label(row)}": row for i, row in enumerate(rows[page * 8:page * 8 + 8], page * 8)}
        options = list(choices)
        if page:
            options.append("Previous")
        if (page + 1) * 8 < len(rows):
            options.append("Next")
        options.append("Back")
        answer = str(await client.handset_input(prompt, type="select", options=options) or "").strip()
        if answer.lower() == "back":
            return None
        if answer in choices:
            return choices[answer]
        if answer == "Next" and "Next" in options:
            page += 1
        elif answer == "Previous" and page:
            page -= 1
        else:
            await client.alert("Choose an item from the list.")
    return None
