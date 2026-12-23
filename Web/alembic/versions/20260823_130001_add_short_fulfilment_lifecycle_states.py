"""add accepted-short lifecycle states to the seeded default config

Revision ID: 20260823_130001
Revises: 20260823_120001
Create Date: 2026-08-23 13:00:01
"""

import json

from alembic import op
import sqlalchemy as sa


revision = "20260823_130001"
down_revision = "20260823_120001"
branch_labels = None
depends_on = None


LEGACY_ORDER_STATUSES = [
    "NEW",
    "ALLOCATING",
    "ALLOCATED",
    "RELEASED",
    "PICKING",
    "PICKED",
    "PACKING",
    "SHIPPED",
    "CANCELLED",
]
LEGACY_WAVE_STATUSES = [
    "CREATED",
    "ALLOCATING",
    "ALLOCATED",
    "CLUSTERING",
    "CLUSTERED",
    "READY",
    "RELEASED",
    "PICKING",
    "PICKED",
    "PACKING",
    "SHIPPED",
    "COMPLETE",
    "CANCELLED",
]
SHORT_ORDER_STATUSES = [
    "NEW",
    "ALLOCATING",
    "ALLOCATED",
    "RELEASED",
    "PICKING",
    "PICKED",
    "PICKED_WITH_SHORTS",
    "PACKING",
    "SHIPPED",
    "SHIPPED_WITH_SHORTS",
    "SHORTED",
    "CANCELLED",
]
SHORT_WAVE_STATUSES = [
    "CREATED",
    "ALLOCATING",
    "ALLOCATED",
    "CLUSTERING",
    "CLUSTERED",
    "READY",
    "RELEASED",
    "PICKING",
    "PICKED",
    "PICKED_WITH_SHORTS",
    "PACKING",
    "SHIPPED",
    "COMPLETE",
    "COMPLETE_WITH_SHORTS",
    "CANCELLED",
]


def _statuses(section):
    return [str(rule.get("status") or "").upper() for rule in section.get("rules", [])]


def _insert_after(rules, status, rule):
    index = next(
        index
        for index, existing in enumerate(rules)
        if str(existing.get("status") or "").upper() == status
    )
    rules.insert(index + 1, rule)


def _upgrade_seeded_default(config):
    order = config.get("order") or {}
    wave = config.get("wave") or {}
    if _statuses(order) != LEGACY_ORDER_STATUSES or _statuses(wave) != LEGACY_WAVE_STATUSES:
        return None

    order_rules = order["rules"]
    _insert_after(
        order_rules,
        "PICKED",
        {
            "status": "PICKED_WITH_SHORTS",
            "when": {
                "all_orderlines_picked": True,
                "any_fulfilment_shortfall": True,
            },
        },
    )
    shipped = next(rule for rule in order_rules if str(rule.get("status")).upper() == "SHIPPED")
    shipped["when"] = {
        "all_orderlines_shipped": True,
        "any_orderline_shipped": True,
    }
    _insert_after(
        order_rules,
        "SHIPPED",
        {
            "status": "SHIPPED_WITH_SHORTS",
            "when": {
                "all_orderlines_shipped": True,
                "any_orderline_shipped": True,
                "any_fulfilment_shortfall": True,
            },
        },
    )
    _insert_after(
        order_rules,
        "SHIPPED_WITH_SHORTS",
        {
            "status": "SHORTED",
            "when": {
                "all_orderlines_picked": True,
                "all_fulfilment_zero": True,
                "any_fulfilment_shortfall": True,
            },
        },
    )
    order["terminal_statuses"] = [
        "SHIPPED",
        "SHIPPED_WITH_SHORTS",
        "SHORTED",
        "CANCELLED",
    ]

    wave_rules = wave["rules"]
    _insert_after(
        wave_rules,
        "PICKED",
        {
            "status": "PICKED_WITH_SHORTS",
            "when": {
                "all_orderlines_picked": True,
                "any_fulfilment_shortfall": True,
            },
        },
    )
    wave_shipped = next(
        rule for rule in wave_rules if str(rule.get("status")).upper() == "SHIPPED"
    )
    wave_shipped["when"] = {
        "all_orderlines_shipped": True,
        "any_orderline_shipped": True,
    }
    _insert_after(
        wave_rules,
        "COMPLETE",
        {
            "status": "COMPLETE_WITH_SHORTS",
            "when": {
                "all_orderlines_shipped": True,
                "all_pick_tasks_terminal": True,
                "any_fulfilment_shortfall": True,
            },
        },
    )
    wave["terminal_statuses"] = ["COMPLETE", "COMPLETE_WITH_SHORTS", "CANCELLED"]
    return config


def _downgrade_seeded_default(config):
    order = config.get("order") or {}
    wave = config.get("wave") or {}
    if _statuses(order) != SHORT_ORDER_STATUSES or _statuses(wave) != SHORT_WAVE_STATUSES:
        return None

    order["rules"] = [
        rule
        for rule in order["rules"]
        if str(rule.get("status") or "").upper()
        not in {"PICKED_WITH_SHORTS", "SHIPPED_WITH_SHORTS", "SHORTED"}
    ]
    order_shipped = next(
        rule for rule in order["rules"] if str(rule.get("status")).upper() == "SHIPPED"
    )
    order_shipped["when"] = {"all_orderlines_shipped": True}
    order["terminal_statuses"] = ["SHIPPED", "CANCELLED"]

    wave["rules"] = [
        rule
        for rule in wave["rules"]
        if str(rule.get("status") or "").upper()
        not in {"PICKED_WITH_SHORTS", "COMPLETE_WITH_SHORTS"}
    ]
    wave_shipped = next(
        rule for rule in wave["rules"] if str(rule.get("status")).upper() == "SHIPPED"
    )
    wave_shipped["when"] = {"all_orderlines_shipped": True}
    wave["terminal_statuses"] = ["COMPLETE", "CANCELLED"]
    return config


def upgrade() -> None:
    connection = op.get_bind()
    row = connection.execute(
        sa.text("SELECT value FROM engine.global_settings WHERE key = 'lifecycle_config'")
    ).first()
    if row is None or not row[0]:
        return

    try:
        config = json.loads(row[0])
    except (TypeError, ValueError):
        return
    upgraded = _upgrade_seeded_default(config)
    if upgraded is None:
        return

    connection.execute(
        sa.text(
            """
            UPDATE engine.global_settings
            SET value = :value,
                updated_at = CURRENT_TIMESTAMP
            WHERE key = 'lifecycle_config'
            """
        ),
        {"value": json.dumps(upgraded, indent=2)},
    )


def downgrade() -> None:
    connection = op.get_bind()
    row = connection.execute(
        sa.text("SELECT value FROM engine.global_settings WHERE key = 'lifecycle_config'")
    ).first()
    if row is None or not row[0]:
        return

    try:
        config = json.loads(row[0])
    except (TypeError, ValueError):
        return
    downgraded = _downgrade_seeded_default(config)
    if downgraded is None:
        return

    connection.execute(
        sa.text(
            """
            UPDATE engine.global_settings
            SET value = :value,
                updated_at = CURRENT_TIMESTAMP
            WHERE key = 'lifecycle_config'
            """
        ),
        {"value": json.dumps(downgraded, indent=2)},
    )
