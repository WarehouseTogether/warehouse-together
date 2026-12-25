"""Cluster wave by bulk container scheduled task (API-driven)."""
from datetime import datetime
import logging
from typing import Any, Dict, List, Optional, Tuple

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


def _normalize_task_subtype(task_subtype: Optional[str], default: str = "BULK_PICK") -> Optional[str]:
    normalized = str(task_subtype or default).strip().upper()
    return normalized or None


def _generate_container_lpn(wave_id: int, sequence: int, allocation_batch_id: int) -> str:
    """Generate a deterministic container LPN for a wave."""
    return f"W{wave_id}_A{allocation_batch_id}_C{sequence:03d}"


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


def _wave_ready_for_clustering(wave_id: int, released: bool = False) -> bool:
    """Requested, and fully allocated unless the wave is already released.

    A released wave clusters whatever is allocated and uncovered, so a
    reallocated line gets its pick task while another line is still short.
    """
    response = _api_request(
        "GET",
        f"/api/lifecycle/diagnose/waves/{wave_id}",
        timeout=60,
    )
    signals = response.get("signals", {}) if isinstance(response, dict) else {}
    return bool(
        signals.get("clustering_requested")
        and (released or signals.get("all_orderlines_allocated"))
    )


def _get_wave_allocations(wave_id: int) -> List[Dict[str, Any]]:
    response = _api_request(
        "GET",
        f"/api/waves/{wave_id}/allocations",
        params={"include[dimensions]": "true", "uncovered_only": "true"},
        timeout=120,
    )
    payload = _extract_data(response) or {}
    allocations = payload.get("allocations", [])
    if not isinstance(allocations, list):
        raise SchedulerApiError(
            f"Unexpected response shape from GET /api/waves/{wave_id}/allocations"
        )
    return allocations


def _compute_container_cube(container_type_id: str, type_payload: Dict[str, Any]) -> int:
    cube = type_payload.get("cube")
    if cube is None:
        length = type_payload.get("length")
        width = type_payload.get("width")
        height = type_payload.get("height")
        if None not in (length, width, height):
            cube = int(length) * int(width) * int(height)

    if cube is None:
        raise ValueError(
            f"Container type '{container_type_id}' has no cube and missing dimensions"
        )

    cube = int(cube)
    if cube <= 0:
        raise ValueError(
            f"Container type '{container_type_id}' has invalid cube value ({cube})"
        )
    return cube


def _load_container_types(container_list_str: str) -> List[Dict[str, Any]]:
    """Load and validate container type capacities via API."""
    container_ids = _parse_csv_values(container_list_str)
    if not container_ids:
        return []

    container_types = []
    for container_type_id in container_ids:
        response = _api_request(
            "GET",
            f"/api/container-types/{container_type_id}",
            timeout=30,
        )
        payload = _extract_data(response)
        if not isinstance(payload, dict):
            raise ValueError(f"Container type '{container_type_id}' not found")

        cube = _compute_container_cube(container_type_id, payload)
        container_types.append({"id": container_type_id, "cube": cube})

    container_types.sort(key=lambda x: x["cube"])
    return container_types


def _split_allocation_via_api(allocation_id: int, first_quantity: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    response = _api_request(
        "POST",
        f"/api/allocations/{allocation_id}/split",
        payload={"first_quantity": int(first_quantity)},
        timeout=60,
    )
    if not isinstance(response, dict):
        raise SchedulerApiError(f"Unexpected split response for allocation {allocation_id}")

    first_alloc = response.get("original_allocation")
    second_alloc = response.get("new_allocation")
    if not isinstance(first_alloc, dict) or not isinstance(second_alloc, dict):
        raise SchedulerApiError(f"Missing split payload for allocation {allocation_id}")

    return first_alloc, second_alloc


def _create_pick_task_for_container(
    wave_id: int,
    wave_priority: int,
    container_lpn: str,
    container_type_id: Optional[str],
    allocation_ids: List[int],
    task_type: str,
    task_subtype: Optional[str],
    task_header_status: str,
    task_detail_status: str,
) -> Optional[int]:
    details = [
        {
            "sequence": sequence,
            "status": task_detail_status,
            "allocation_id": int(allocation_id),
            "to_container_id": container_lpn,
        }
        for sequence, allocation_id in enumerate(allocation_ids, 1)
    ]

    payload: Dict[str, Any] = {
        "task_type": _normalize_task_type(task_type),
        "wave_id": wave_id,
        "task_subtype": _normalize_task_subtype(task_subtype),
        "reference": f"WAVE_{wave_id}_{container_lpn}",
        "status": task_header_status,
        "priority": int(wave_priority),
        "notes": f"Clustered bulk container for wave {wave_id}, type: {container_type_id}",
        "container": {"id": container_lpn},
        "details": details,
    }

    if container_type_id:
        payload["container"]["type_id"] = container_type_id

    response = _api_request("POST", "/api/tasks", payload=payload, timeout=120)
    data = _extract_data(response)
    if isinstance(data, dict) and data.get("id") is not None:
        return int(data["id"])
    return None


def _update_wave_status(wave_id: int, new_status: str, expected_status: Optional[str]) -> None:
    payload: Dict[str, Any] = {"status": new_status}
    if expected_status:
        payload["expected_current_status"] = expected_status
    _api_request("PATCH", f"/api/waves/{wave_id}/status", payload=payload, timeout=30)


def _smallest_container_that_fits(
    container_types: List[Dict[str, Any]],
    required_volume: int,
) -> Dict[str, Any]:
    if required_volume <= 0:
        return container_types[0]
    for container_type in container_types:
        if required_volume <= container_type["cube"]:
            return container_type
    return container_types[-1]


def _cluster_wave_by_bulk_container(
    wave: Dict[str, Any],
    allowed_containers: str = "",
    split_by_container_capacity: bool = False,
    created_task_type: str = "PICK",
    created_task_subtype: Optional[str] = "BULK_PICK",
    task_header_status: str = "PLANNED",
    task_detail_status: str = "PLANNED",
) -> Dict[str, Any]:
    """Cluster a wave into a bulk pick flow by orchestrating web APIs."""
    wave_id = int(wave["id"])
    wave_priority = int(wave.get("priority") or 50)
    after_status = "READY"
    if wave.get("released_at"):
        task_header_status = task_detail_status = "RELEASED"

    report: Dict[str, Any] = {
        "success": False,
        "wave_id": wave_id,
        "containers_created": 0,
        "task_headers_created": 0,
        "task_details_created": 0,
        "allocations_split": 0,
        "total_volume_packed": 0,
        "created_task_ids": [],
        "errors": [],
    }

    try:
        if not _wave_ready_for_clustering(wave_id, released=bool(wave.get("released_at"))):
            report["success"] = True
            return report

        container_types = _load_container_types(allowed_containers)
        if split_by_container_capacity and not container_types:
            raise ValueError(
                "'allowed_containers' is required when split_by_container_capacity is enabled"
            )

        allocations = _get_wave_allocations(wave_id)
        if not allocations:
            _update_wave_status(
                wave_id=wave_id,
                new_status=after_status,
                expected_status=None,
            )
            report["success"] = True
            return report

        allocation_batch_id = min(int(row["allocation_id"]) for row in allocations)

        if not split_by_container_capacity:
            container_lpn = _generate_container_lpn(wave_id, 1, allocation_batch_id)
            chosen_container_type_id = container_types[-1]["id"] if container_types else None
            allocation_ids = [int(a["allocation_id"]) for a in allocations]

            task_id = _create_pick_task_for_container(
                wave_id=wave_id,
                wave_priority=wave_priority,
                container_lpn=container_lpn,
                container_type_id=chosen_container_type_id,
                allocation_ids=allocation_ids,
                task_type=created_task_type,
                task_subtype=created_task_subtype,
                task_header_status=task_header_status,
                task_detail_status=task_detail_status,
            )

            report["containers_created"] = 1
            report["task_headers_created"] = 1
            report["task_details_created"] = len(allocation_ids)
            report["total_volume_packed"] = sum(
                int(a.get("allocation_volume") or 0) for a in allocations
            )
            if task_id is not None:
                report["created_task_ids"].append(task_id)
        else:
            container_sequence = 0
            current_container: Optional[Dict[str, Any]] = None
            max_capacity = container_types[-1]["cube"]

            def flush_current_container() -> None:
                nonlocal current_container
                if not current_container or not current_container["allocation_ids"]:
                    current_container = None
                    return

                task_id = _create_pick_task_for_container(
                    wave_id=wave_id,
                    wave_priority=wave_priority,
                    container_lpn=current_container["lpn"],
                    container_type_id=current_container["type_id"],
                    allocation_ids=current_container["allocation_ids"],
                    task_type=created_task_type,
                    task_subtype=created_task_subtype,
                    task_header_status=task_header_status,
                    task_detail_status=task_detail_status,
                )
                report["containers_created"] += 1
                report["task_headers_created"] += 1
                report["task_details_created"] += len(current_container["allocation_ids"])
                if task_id is not None:
                    report["created_task_ids"].append(task_id)
                current_container = None

            for allocation in allocations:
                remaining_alloc_id = int(allocation["allocation_id"])
                remaining_qty = int(allocation.get("allocation_quantity") or 0)
                product_cube = int(allocation.get("product_cube") or 0)
                remaining_volume = (
                    product_cube * remaining_qty
                    if product_cube > 0
                    else int(allocation.get("allocation_volume") or 0)
                )

                while True:
                    if current_container is None:
                        selected_type = _smallest_container_that_fits(
                            container_types=container_types,
                            required_volume=remaining_volume,
                        )
                        container_sequence += 1
                        current_container = {
                            "lpn": _generate_container_lpn(wave_id, container_sequence, allocation_batch_id),
                            "type_id": selected_type["id"],
                            "capacity": selected_type["cube"],
                            "used_volume": 0,
                            "allocation_ids": [],
                        }

                    if remaining_volume <= 0:
                        current_container["allocation_ids"].append(remaining_alloc_id)
                        break

                    remaining_capacity = (
                        current_container["capacity"] - current_container["used_volume"]
                    )
                    if remaining_volume <= remaining_capacity:
                        current_container["allocation_ids"].append(remaining_alloc_id)
                        current_container["used_volume"] += remaining_volume
                        report["total_volume_packed"] += remaining_volume
                        break

                    qty_that_fits = (
                        int(remaining_capacity // product_cube) if product_cube > 0 else 0
                    )
                    if qty_that_fits > 0 and qty_that_fits < remaining_qty:
                        first_alloc, second_alloc = _split_allocation_via_api(
                            allocation_id=remaining_alloc_id,
                            first_quantity=qty_that_fits,
                        )
                        report["allocations_split"] += 1

                        first_id = int(first_alloc["id"])
                        first_qty = int(first_alloc["quantity"])
                        first_volume = first_qty * product_cube

                        current_container["allocation_ids"].append(first_id)
                        current_container["used_volume"] += first_volume
                        report["total_volume_packed"] += first_volume

                        remaining_alloc_id = int(second_alloc["id"])
                        remaining_qty = int(second_alloc["quantity"])
                        remaining_volume = remaining_qty * product_cube

                        flush_current_container()
                        continue

                    flush_current_container()

                    if remaining_volume > max_capacity and product_cube > 0:
                        qty_for_largest = int(max_capacity // product_cube)
                        if qty_for_largest <= 0 or qty_for_largest >= remaining_qty:
                            raise ValueError(
                                f"Unable to split allocation {remaining_alloc_id} for container capacity"
                            )

                        largest_type = container_types[-1]
                        container_sequence += 1
                        current_container = {
                            "lpn": _generate_container_lpn(wave_id, container_sequence, allocation_batch_id),
                            "type_id": largest_type["id"],
                            "capacity": largest_type["cube"],
                            "used_volume": 0,
                            "allocation_ids": [],
                        }

                        first_alloc, second_alloc = _split_allocation_via_api(
                            allocation_id=remaining_alloc_id,
                            first_quantity=qty_for_largest,
                        )
                        report["allocations_split"] += 1

                        first_id = int(first_alloc["id"])
                        first_qty = int(first_alloc["quantity"])
                        first_volume = first_qty * product_cube

                        current_container["allocation_ids"].append(first_id)
                        current_container["used_volume"] += first_volume
                        report["total_volume_packed"] += first_volume
                        flush_current_container()

                        remaining_alloc_id = int(second_alloc["id"])
                        remaining_qty = int(second_alloc["quantity"])
                        remaining_volume = remaining_qty * product_cube
                        continue

                    continue

            flush_current_container()

        _update_wave_status(
            wave_id=wave_id,
            new_status=after_status,
            expected_status=None,
        )
        report["success"] = True
    except Exception as e:
        report["errors"].append(
            f"Error clustering wave {wave_id} in bulk mode via API: {str(e)}"
        )

    return report


@scheduled_task(
    name="Cluster Wave by Bulk Container",
    description=(
        "Creates one large bulk pick per wave (across all orders). "
        "Optionally splits into multiple containers by volume capacity."
    ),
)
def cluster_wave_by_bulk_container(config):
    """
    Cluster allocations in waves into a bulk pick flow.

    This API-driven task:
    1) discovers candidate waves with pending clustering requests,
    2) retrieves allocation-level detail for each wave,
    3) clusters allocations into one or more containers,
    4) creates picking tasks via Tasks API,
    5) clears the clustering request and recomputes lifecycle status.

    Candidate waves are discovered by the durable clustering request marker
    (``clustering_requested_at``), not by the cached lifecycle status.

    Configuration Parameters:
        wave_strategy_to_apply: Optional comma-separated wave strategy IDs to include
        split_by_container_capacity: If True, split bulk pick into containers by capacity
        allowed_containers: Optional comma-separated container types; required if split is enabled
        batch_size: Maximum number of waves to process per run (default: 10)
        created_task_type: Task type to create for clustered bulk tasks (default: "PICK")
        created_task_subtype: Task subtype to create for clustered bulk tasks (default: "BULK_PICK")
        task_header_status: Status for created task headers (default: "PLANNED")
        task_detail_status: Status for created task details (default: "PLANNED")
    """
    wave_strategy_to_apply = config.get(
        "wave_strategy_to_apply",
        default="",
        type="String",
        description="Optional comma-separated wave strategy IDs to process",
    )

    split_by_container_capacity = config.get(
        "split_by_container_capacity",
        default=False,
        type="Boolean",
        description="If true, split bulk pick into multiple containers based on capacity",
    )

    allowed_containers = config.get(
        "allowed_containers",
        default="",
        type="String",
        description=(
            "Optional comma-separated container type IDs "
            "(required when split_by_container_capacity is true)"
        ),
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
            description="Task type to create for clustered bulk tasks (default: PICK)",
        )
    )

    created_task_subtype = _normalize_task_subtype(
        config.get(
            "created_task_subtype",
            default="BULK_PICK",
            type="String",
            description="Task subtype to create for clustered bulk tasks (default: BULK_PICK)",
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

    strategy_ids = _parse_csv_values(wave_strategy_to_apply)

    logger.debug("[Cluster Wave by Bulk Container] Starting at %s", datetime.utcnow())
    logger.debug(
        "Configuration: pending_request=true, strategies=%s, split=%s, containers=%s, "
        "batch=%s, created_task_type=%s, created_task_subtype=%s, "
        "task_header_status=%s, task_detail_status=%s",
        strategy_ids if strategy_ids else "ALL",
        split_by_container_capacity,
        allowed_containers,
        batch_size,
        created_task_type,
        created_task_subtype,
        task_header_status,
        task_detail_status,
    )

    if split_by_container_capacity and not _parse_csv_values(allowed_containers):
        error_msg = (
            "Configuration error: 'allowed_containers' is required when "
            "'split_by_container_capacity' is enabled"
        )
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

    logger.info("Found %s wave(s) to cluster in bulk mode", len(waves))

    total_containers = 0
    total_task_headers = 0
    total_task_details = 0
    total_splits = 0
    total_volume = 0
    waves_processed = 0
    waves_failed = 0
    created_task_ids: List[int] = []
    errors = []

    for wave in waves:
        wave_id = wave.get("id")
        logger.info(
            "Processing wave %s (%s) in bulk mode via API",
            wave_id,
            wave.get("name"),
        )
        try:
            result = _cluster_wave_by_bulk_container(
                wave=wave,
                allowed_containers=allowed_containers,
                split_by_container_capacity=split_by_container_capacity,
                created_task_type=created_task_type,
                created_task_subtype=created_task_subtype,
                task_header_status=task_header_status,
                task_detail_status=task_detail_status,
            )

            if result["success"]:
                total_containers += result["containers_created"]
                total_task_headers += result["task_headers_created"]
                total_task_details += result["task_details_created"]
                total_splits += result["allocations_split"]
                total_volume += result["total_volume_packed"]
                created_task_ids.extend(result.get("created_task_ids", []))
                waves_processed += 1
                logger.info(
                    "Wave %s clustered in bulk mode: %s containers, %s details, %s splits",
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
        "total_volume_packed": total_volume,
        "created_task_ids": created_task_ids,
        "errors": errors,
    }

    logger.info(
        "[Cluster Wave by Bulk Container] Completed: %s waves processed, %s failed, "
        "%s containers created, %s task details, %s allocations split",
        waves_processed,
        waves_failed,
        total_containers,
        total_task_details,
        total_splits,
    )

    return summary
