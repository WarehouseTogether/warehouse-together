# Located in: Scheduler/discovery.py
import importlib
import logging
import pkgutil
import sys
from pathlib import Path
import ast
from typing import Optional

# job_registry is defined in Scheduler.decorators
# Tasks use @scheduled_task, which populates that registry when modules are imported.

logger = logging.getLogger(__name__)

class SchedulerSettingsVisitor(ast.NodeVisitor):
    """
    An AST visitor to find config.get calls and extract setting definitions in scheduler tasks.
    Similar to the handset process settings visitor.
    """
    def __init__(self):
        self.settings = {}

    def visit_Await(self, node):
        # We need to visit the awaited expression, which might be the config.get call
        self.visit(node.value)

    def visit_Call(self, node):
        # Check if it's an attribute call like 'config.get'
        if isinstance(node.func, ast.Attribute):
            # Check if the attribute name is 'get'
            if node.func.attr == 'get':
                # Check if the object being called on is named 'config' (simple check)
                if isinstance(node.func.value, ast.Name) and node.func.value.id == 'config':
                    self._extract_setting(node)
        
        # Continue traversing the tree
        self.generic_visit(node)

    def _extract_setting(self, node):
        setting_key = None
        setting_info = {'type': None, 'description': None, 'default': None, 'options': None}
        
        # Extract positional arguments (expecting setting key as the first)
        if len(node.args) >= 1:
            arg = node.args[0]
            # In modern Python (3.8+), literals are ast.Constant
            # In older Python, they might be ast.Str, ast.Num, ast.NameConstant
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                setting_key = arg.value
            elif isinstance(arg, ast.Str): # Python < 3.8
                 setting_key = arg.s

        if not setting_key:
            logger.warning(f"Could not extract setting key from config.get call in AST at line {node.lineno}")
            return # Cannot proceed without a key

        # Extract keyword arguments
        for keyword in node.keywords:
            arg_name = keyword.arg
            if arg_name in setting_info:
                value_node = keyword.value
                extracted_value = None
                if isinstance(value_node, ast.List):
                    extracted_value = []
                    for item_node in value_node.elts:
                        if isinstance(item_node, ast.Constant):
                            extracted_value.append(item_node.value)
                        elif isinstance(item_node, ast.Str):
                            extracted_value.append(item_node.s)
                        else:
                            extracted_value = None
                            break
                elif isinstance(value_node, ast.Constant): # Python 3.8+ for str, num, bool, None
                    extracted_value = value_node.value
                elif isinstance(value_node, ast.Str): # Python < 3.8 String
                    extracted_value = value_node.s
                elif isinstance(value_node, ast.Num): # Python < 3.8 Number
                    extracted_value = value_node.n
                elif isinstance(value_node, ast.NameConstant): # Python < 3.8 Boolean/None
                    extracted_value = value_node.value
                
                if extracted_value is not None:
                     setting_info[arg_name] = extracted_value
                else:
                     logger.warning(f"Could not extract literal value for keyword '{arg_name}' in config.get('{setting_key}') call at line {node.lineno}")

        # Basic validation: Ensure we got essential info
        if setting_info['type'] is not None and setting_info['description'] is not None and setting_info['default'] is not None:
            # Add 'value' field, populated from 'default'
            setting_info['value'] = setting_info['default']
            if setting_info.get("options") is None:
                setting_info.pop("options", None)
            self.settings[setting_key] = setting_info
        else:
             logger.warning(f"Incomplete setting info extracted for config.get('{setting_key}') call at line {node.lineno}. Missing type, description, or default.")

def discover_task_settings(scan_path: Path):
    """
    Discover settings in scheduler task files by parsing config.get calls.
    
    Args:
        scan_path (Path): The path to scan for task files
        
    Returns:
        dict: Mapping of task file paths to their discovered settings
    """
    task_settings = {}
    
    if not scan_path.is_dir():
        logger.warning(f"Task settings discovery path '{scan_path}' is not a directory or does not exist.")
        return task_settings
    
    for file_path in scan_path.rglob("*.py"):
        if file_path.name.startswith("__"):
            continue
            
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
                
            # Parse settings using AST
            try:
                tree = ast.parse(content)
                visitor = SchedulerSettingsVisitor()
                visitor.visit(tree)
                
                if visitor.settings:
                    relative_path = file_path.relative_to(scan_path)
                    task_settings[str(relative_path)] = visitor.settings
                    logger.debug(f"Discovered settings in {relative_path}: {visitor.settings}")
                    
            except SyntaxError as e:
                logger.error(f"AST SyntaxError parsing settings in {file_path}: {e}")
            except Exception as e:
                logger.error(f"Error parsing settings with AST in {file_path}: {e}")
                
        except Exception as e:
            logger.error(f"Error reading file {file_path}: {e}")
    
    return task_settings


def reconcile_job_settings(existing_settings: Optional[dict], discovered_settings: Optional[dict]):
    """
    Reconcile persisted job settings against the settings discovered in code.

    The discovered task schema is treated as the source of truth for which
    settings exist and for their metadata, while preserving any current user
    value for matching keys.

    Returns:
        tuple[dict, dict]: The reconciled settings payload and a summary of
        the changes made.
    """
    existing_settings = existing_settings if isinstance(existing_settings, dict) else {}
    discovered_settings = discovered_settings if isinstance(discovered_settings, dict) else {}

    reconciled_settings = {}
    added = 0
    updated = 0

    for setting_key, discovered_setting in discovered_settings.items():
        if not isinstance(discovered_setting, dict):
            logger.warning("Skipping malformed discovered setting '%s': expected dict", setting_key)
            continue

        reconciled_setting = dict(discovered_setting)
        existing_setting = existing_settings.get(setting_key)
        existing_has_key = setting_key in existing_settings

        if isinstance(existing_setting, dict) and "value" in existing_setting:
            reconciled_setting["value"] = existing_setting["value"]
        elif "value" not in reconciled_setting:
            reconciled_setting["value"] = reconciled_setting.get("default")

        if existing_has_key:
            if existing_setting != reconciled_setting:
                updated += 1
        else:
            added += 1

        reconciled_settings[setting_key] = reconciled_setting

    removed = sum(1 for setting_key in existing_settings if setting_key not in discovered_settings)

    return reconciled_settings, {
        "added": added,
        "updated": updated,
        "removed": removed,
        "changed": reconciled_settings != existing_settings,
    }

def discover_tasks(scan_path: Path, module_prefix: str, force_refresh: bool = False):
    """Dynamically discovers and imports task modules from 'scan_path'.

    Modules are expected to use the @scheduled_task decorator, which populates
    the job_registry in Scheduler.decorators when modules are imported.

    Args:
        scan_path (Path): The absolute filesystem path to the directory containing task modules.
        module_prefix (str): The Python import prefix for modules in that path 
                             (e.g., "Scheduler.tasks").
        force_refresh (bool): When True, clear and rebuild the in-memory registry
                              by reloading discovered task modules.
    """
    logger.info(f"Starting task discovery in '{scan_path}' with module prefix '{module_prefix}'.")
    
    if not scan_path.is_dir():
        logger.warning(f"Task discovery path '{scan_path}' is not a directory or does not exist. Skipping task discovery.")
        return

    if force_refresh:
        from .decorators import job_registry
        job_registry.clear()
        logger.info("Cleared existing task registry before refresh.")

    imported_count = 0
    for finder, name, ispkg in pkgutil.walk_packages(path=[str(scan_path)], prefix=module_prefix + '.'):
        if not ispkg:
            try:
                if force_refresh and name in sys.modules:
                    importlib.reload(sys.modules[name])  # Re-run decorators for existing modules
                else:
                    importlib.import_module(name)  # This executes the module & its decorators
                logger.debug(f"Successfully imported task module: {name}")
                imported_count += 1
            except ImportError as e:
                logger.error(f"Failed to import task module {name}: {e}", exc_info=True)
            except Exception as e:
                logger.error(f"Error during import or registration of tasks from {name}: {e}", exc_info=True)
    
    if imported_count > 0:
        logger.info(f"Task discovery complete. Imported {imported_count} module(s).")
    else:
        logger.info(f"Task discovery complete. No task modules found or imported from '{scan_path}'.")

    # For debugging, you can inspect the job_registry here if needed:
    # from .decorators import job_registry
    # logger.debug(f"Job registry after discovery: {job_registry}") 
