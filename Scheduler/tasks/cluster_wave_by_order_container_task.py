"""Cluster wave by order container scheduled task (API-driven)."""
from datetime import datetime
import logging
from typing import Any, Dict, List, Optional

import requests

from Scheduler.config import get_web_base_url, get_api_headers
from Scheduler.decorators import scheduled_task

logger = logging.getLogger(__name__)


class SchedulerApiError(RuntimeError):
    """Raised when an API call used by the scheduler fails."""


def _api_request(
    method: str,
    path: str,
    payload: Optional[dict] = None,
    params: Optional[dict] = None,
    timeout: int = 60,
) -> Dict[str, Any]:
    """Call the web API and return parsed JSON."""
    url = f"{get_web_base_url()}{path}"
    headers = get_api_headers()

    try:
        response = requests.request(
            method=method.upper(),
            url=url,
            headers=headers,
            json=payload,
            params=params,
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.exceptions.HTTPError as e:
        error_content = e.response.text if e.response else "No response content"
        raise SchedulerApiError(
            f"{method.upper()} {path} failed: {e} - {error_content[:500]}"
        ) from e
    except requests.exceptions.RequestException as e:
        raise SchedulerApiError(f"{method.upper()} {path} failed: {e}") from e

    if not response.text:
        return {}

    try:
        return response.json()
    except requests.exceptions.JSONDecodeError as e:
        raise SchedulerApiError(
            f"{method.upper()} {path} returned non-JSON response"
        ) from e


def _extract_data(response_json: Dict[str, Any]) -> Any:
    """Extract envelope data where applicable."""
    if isinstance(response_json, dict) and "data" in response_json:
        return response_json["data"]
    return response_json


def _parse_csv_values(raw_value: str) -> List[str]:
    if not raw_value:
        return []
    return [item.strip() for item in str(raw_value).split(",") if item.strip()]


def _normalize_task_type(task_type: Optional[str], default: str = "PICK") -> str:
    normalized = str(task_type or default).strip().upper()
    return normalized or default


def _discover_waves(
    strategy_ids: List[str],
    limit: int,
) -> List[Dict[str, Any]]:
    params = {
        "filter[clustering_requested]": "true",
        "limit": int(limit),
        "sort": "-priority,created_at",
    }
    if strategy_ids:
        params["filter[wave_strategy_id]"] = ",".join(strategy_ids)

    response = _api_request("GET", "/api/waves", params=params, timeout=60)
    waves = response.get("data", [])
    if not isinstance(waves, list):
        raise SchedulerApiError("Unexpected response shape from GET /api/waves")
    return waves


def _cluster_wave_by_order_container(
    wave: Dict[str, Any],
    allowed_containers: str,
    created_task_type: str = "PICK",
    task_header_status: str = "PLANNED",
    task_detail_status: str = "PLANNED",
    created_task_subtype: str = "",
    full_pallet_subtype: str = "",
) -> Dict[str, Any]:
    """Cluster one wave through the web API, which does it in one transaction.

    The engine (Web/engine/movement/cluster_wave_by_order_container.py) owns
    the packing logic, the released-wave rules and the status update; a wave
    is either fully clustered or left unchanged for the next run.
    """
    wave_id = int(wave["id"])
    empty = {
        "success": False, "wave_id": wave_id, "containers_created": 0, "task_headers_created": 0,
        "task_details_created": 0, "allocations_split": 0, "total_volume_packed": 0, "errors": [],
    }
    try:
        response = _api_request(
            "POST",
            f"/api/waves/{wave_id}/cluster",
            payload={
                "allowed_containers": allowed_containers,
                "created_task_type": _normalize_task_type(created_task_type),
                "task_header_status": task_header_status,
                "task_detail_status": task_detail_status,
                **({"created_task_subtype": created_task_subtype} if created_task_subtype else {}),
                **({"full_pallet_subtype": full_pallet_subtype} if full_pallet_subtype else {}),
            },
            timeout=300,
        )
    except Exception as e:
        return {**empty, "errors": [f"Error clustering wave {wave_id} by order via API: {e}"]}
    report = _extract_data(response)
    if not isinstance(report, dict):
        return {**empty, "errors": [f"Unexpected response clustering wave {wave_id}"]}
    return {**empty, **report}


@scheduled_task(
    name="Cluster Wave by Order Container",
    description=(
        "Groups allocations into physical containers for each order based on "
        "volume and creates container tasks for waves with pending clustering requests."
    ),
)
def cluster_wave_by_order_container(config):
    """
    Cluster allocations in waves into order-scoped containers via web APIs.

    Candidate waves are discovered by the durable clustering request marker
    (``clustering_requested_at``), not by the cached lifecycle status.

    Configuration Parameters:
        wave_strategy_to_apply: Optional comma-separated wave strategy IDs to include
        allowed_containers: Comma-separated list of container type IDs
        batch_size: Maximum number of waves to process per run (default: 10)
        created_task_type: Task type to create for clustered container tasks (default: "PICK")
        task_header_status: Status to set for created task headers (default: "PLANNED")
        task_detail_status: Status to set for created task details (default: "PLANNED")
        created_task_subtype: Optional subtype for the container tasks
        full_pallet_subtype: Optional subtype that gives each whole pallet its own task
    """
    wave_strategy_to_apply = config.get(
        "wave_strategy_to_apply",
        default="",
        type="String",
        description="Optional comma-separated wave strategy IDs to process",
    )

    allowed_containers = config.get(
        "allowed_containers",
        default="",
        type="String",
        description="Comma-separated list of container type IDs to use",
    )

    batch_size = config.get(
        "batch_size",
        default=10,
        type="Integer",
        description="Maximum number of waves to process in one run",
    )

    created_task_type = _normalize_task_type(
        config.get(
            "created_task_type",
            default="PICK",
            type="String",
            description=(
                "Task type to create for clustered containers "
                "(use a move-capable type such as PICK unless your execution flow supports another type)"
            ),
        )
    )

    task_header_status = config.get(
        "task_header_status",
        default="PLANNED",
        type="String",
        description="Status to set for created task headers (e.g., PLANNED, RELEASED)",
    )

    task_detail_status = config.get(
        "task_detail_status",
        default="PLANNED",
        type="String",
        description="Status to set for created task details (e.g., PLANNED, RELEASED)",
    )

    created_task_subtype = str(config.get(
        "created_task_subtype",
        default="",
        type="String",
        description="Optional task subtype, so that only the matching handset process picks these tasks (e.g., STORE_PICK)",
    ) or "").strip().upper()

    full_pallet_subtype = str(config.get(
        "full_pallet_subtype",
        default="",
        type="String",
        description=(
            "Optional task subtype for whole pallets (e.g., FULL_PALLET). "
            "When set, each pallet that is taken whole gets its own task and is not repacked"
        ),
    ) or "").strip().upper()

    strategy_ids = _parse_csv_values(wave_strategy_to_apply)

    logger.debug("[Cluster Wave by Order Container] Starting at %s", datetime.utcnow())
    logger.debug(
        "Configuration: pending_request=true, strategies=%s, containers=%s, "
        "batch=%s, created_task_type=%s, task_header_status=%s, task_detail_status=%s",
        strategy_ids if strategy_ids else "ALL",
        allowed_containers,
        batch_size,
        created_task_type,
        task_header_status,
        task_detail_status,
    )

    if not allowed_containers or not allowed_containers.strip():
        error_msg = "Configuration error: 'allowed_containers' is required and cannot be empty"
        logger.error(error_msg)
        return {"success": False, "error": error_msg}

    try:
        waves = _discover_waves(
            strategy_ids=strategy_ids,
            limit=int(batch_size),
        )
    except Exception as e:
        error_msg = f"Failed to discover waves for clustering: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return {"success": False, "error": error_msg}

    if not waves:
        strategy_msg = f" and strategy in {strategy_ids}" if strategy_ids else ""
        logger.debug("No waves found with pending clustering request%s", strategy_msg)
        return {
            "success": True,
            "waves_processed": 0,
            "message": f"No waves found with pending clustering request{strategy_msg}",
        }

    logger.info("Found %s wave(s) to cluster by order container", len(waves))

    total_containers = 0
    total_task_headers = 0
    total_task_details = 0
    total_splits = 0
    waves_processed = 0
    waves_failed = 0
    errors = []

    for wave in waves:
        wave_id = wave.get("id")
        logger.info("Processing wave %s (%s)", wave_id, wave.get("name"))

        try:
            result = _cluster_wave_by_order_container(
                wave=wave,
                allowed_containers=allowed_containers,
                created_task_type=created_task_type,
                task_header_status=task_header_status,
                task_detail_status=task_detail_status,
                created_task_subtype=created_task_subtype,
                full_pallet_subtype=full_pallet_subtype,
            )

            if result["success"]:
                total_containers += result["containers_created"]
                total_task_headers += result["task_headers_created"]
                total_task_details += result["task_details_created"]
                total_splits += result["allocations_split"]
                waves_processed += 1

                logger.info(
                    "Wave %s clustered by order: %s containers, %s details, %s splits",
                    wave_id,
                    result["containers_created"],
                    result["task_details_created"],
                    result["allocations_split"],
                )
            else:
                waves_failed += 1
                error_msg = f"Wave {wave_id}: {', '.join(result['errors'])}"
                errors.append(error_msg)
                logger.error(error_msg)
        except Exception as e:
            waves_failed += 1
            error_msg = f"Wave {wave_id}: Unexpected error: {str(e)}"
            errors.append(error_msg)
            logger.error(error_msg, exc_info=True)

    summary = {
        "success": waves_failed == 0,
        "waves_processed": waves_processed,
        "waves_failed": waves_failed,
        "total_containers_created": total_containers,
        "total_task_headers": total_task_headers,
        "total_task_details": total_task_details,
        "total_allocations_split": total_splits,
        "errors": errors,
    }

    logger.info(
        "[Cluster Wave by Order Container] Completed: %s waves processed, %s failed, "
        "%s containers created, %s task details, %s allocations split",
        waves_processed,
        waves_failed,
        total_containers,
        total_task_details,
        total_splits,
    )

    return summary
