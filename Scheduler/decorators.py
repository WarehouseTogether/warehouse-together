from __future__ import annotations

import logging
from typing import Callable, Dict, TypedDict

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Job registry & decorator
# ---------------------------------------------------------------------------

class TaskMetadata(TypedDict):
    func_ref: str
    description: str

job_registry: Dict[str, TaskMetadata] = {}


def scheduled_task(name: str | None = None, description: str | None = None):
    """Decorator to mark a function as a schedulable task.

    Args:
        name (str, optional): A user-friendly name for the task in the UI.
                              If None, the function's __name__ is used.
        description (str, optional): A detailed description of what the task does.
    """
    def decorator(func: Callable[..., object]):
        ui_name = name if name else func.__name__
        # Use provided description, or fallback to docstring, or empty string
        ui_description = description if description else (func.__doc__.strip() if func.__doc__ else "")
        
        module_path = func.__module__  # e.g., Web.engine.Schedulers.my_task_module
        func_ref = f"{module_path}:{func.__name__}"
        
        if ui_name in job_registry and job_registry[ui_name]["func_ref"] != func_ref:
            logger.warning(
                f"Task name '{ui_name}' already registered with a different path \n"
                f"('{job_registry[ui_name]['func_ref']}'). Overwriting with '{func_ref}'. \n"
                f"Consider using a unique name in @scheduled_task(name=...) or ensure filenames/function names are unique."
            )
        
        job_registry[ui_name] = {
            "func_ref": func_ref,
            "description": ui_description
        }
        logger.debug(f"Registered task: '{ui_name}' -> '{func_ref}'")
        return func
    return decorator 
