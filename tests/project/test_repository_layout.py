import ast
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
STATIC_TEMPLATE_REFERENCE = re.compile(r"""url_for\(\s*['"]static['"]\s*,\s*filename\s*=\s*['"]([^'"]+)['"]""")
CSS_URL_REFERENCE = re.compile(r"""url\(\s*(['"]?)([^)'"]+)\1\s*\)""")
PYTHON_SOURCE_ROOTS = (
    ROOT / "Web",
    ROOT / "Scheduler",
    ROOT / "Handset_Server",
    ROOT / "print_worker",
)
LEGACY_WEB_IMPORT_ROOTS = {
    "admin",
    "ai_agent",
    "api",
    "audit",
    "config",
    "database",
    "engine",
    "gui",
    "integrations",
    "logging_config",
    "models",
    "page_ops_service",
    "printing",
    "rate_limit",
    "routes",
    "setup",
    "theming",
    "wave_management",
}


def _python_imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imports.append(node.module)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "import_module"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            imports.append(node.args[0].value)
    return imports


def _production_python_files():
    for source_root in PYTHON_SOURCE_ROOTS:
        for path in source_root.rglob("*.py"):
            if "alembic/versions" not in path.as_posix():
                yield path


def test_compose_is_the_single_production_installation_path() -> None:
    required_paths = (
        ROOT / "Dockerfile",
        ROOT / "compose.yaml",
        ROOT / "warehouse-together",
        ROOT / "requirements.txt",
        ROOT / "requirements.lock",
    )
    obsolete_paths = (
        ROOT / "install.py",
        ROOT / ".playwright-cli" / "templates",
        ROOT / "Handset_Server" / "Dockerfile",
        ROOT / "Handset_Server" / ".vscode",
        ROOT / "Web" / "requirements.txt",
        ROOT / "Handset_Server" / "requirements.txt",
        ROOT / "print_worker" / "requirements.txt",
        ROOT / "print_worker" / "print-worker.service",
        ROOT / "print_worker" / "run_print_worker_tui.py",
        ROOT / "print_worker" / "start_tui.bat",
        ROOT / "print_worker" / "start_tui.sh",
    )

    missing = [str(path.relative_to(ROOT)) for path in required_paths if not path.is_file()]
    returned = [str(path.relative_to(ROOT)) for path in obsolete_paths if path.exists()]

    assert not missing, "Missing canonical production files: " + ", ".join(missing)
    assert not returned, "Obsolete installation paths returned: " + ", ".join(returned)


def test_service_entrypoints_do_not_mutate_python_import_paths() -> None:
    entrypoints = (
        ROOT / "Handset_Server" / "handset_server.py",
        ROOT / "Scheduler" / "run_daemon.py",
        ROOT / "print_worker" / "worker.py",
        ROOT / "Web" / "app.py",
    )

    offenders = [
        str(path.relative_to(ROOT))
        for path in entrypoints
        if "sys.path.insert" in path.read_text(encoding="utf-8")
        or "sys.path.append" in path.read_text(encoding="utf-8")
    ]

    assert not offenders, "Service entrypoints mutate Python import paths: " + ", ".join(offenders)


def test_internal_web_imports_use_the_canonical_package() -> None:
    offenders: list[str] = []

    for path in _production_python_files():
        for module in _python_imports(path):
            if module.split(".", 1)[0] in LEGACY_WEB_IMPORT_ROOTS:
                offenders.append(f"{path.relative_to(ROOT)} imports {module}")

    assert not offenders, "Internal imports must use the Web.* package: " + ", ".join(offenders)


def test_engine_does_not_depend_on_presentation_modules() -> None:
    engine_root = ROOT / "Web" / "engine"
    presentation_roots = ("Web.admin", "Web.gui", "Web.routes")
    offenders: list[str] = []

    for path in engine_root.rglob("*.py"):
        for module in _python_imports(path):
            if module.startswith(presentation_roots) or ".routes" in module:
                offenders.append(f"{path.relative_to(ROOT)} imports {module}")

    assert not offenders, "Engine modules must not import presentation modules: " + ", ".join(offenders)


def test_wave_management_is_split_between_api_and_engine() -> None:
    assert (ROOT / "Web" / "api" / "wave_management.py").is_file()
    assert (ROOT / "Web" / "engine" / "waves" / "service.py").is_file()
    assert not (ROOT / "Web" / "wave_management" / "__init__.py").exists()
    assert not (ROOT / "Web" / "wave_management" / "routes.py").exists()


def test_wave_engine_does_not_depend_on_presentation_modules() -> None:
    wave_engine_root = ROOT / "Web" / "engine" / "waves"
    presentation_roots = ("Web.admin", "Web.api", "Web.gui", "Web.routes")
    offenders: list[str] = []

    for path in wave_engine_root.rglob("*.py"):
        for module in _python_imports(path):
            if module.startswith(presentation_roots) or ".routes" in module:
                offenders.append(f"{path.relative_to(ROOT)} imports {module}")

    assert not offenders, "Wave engine modules import presentation modules: " + ", ".join(offenders)


def test_receiving_engine_uses_canonical_spelling() -> None:
    engine_root = ROOT / "Web" / "engine"
    misspelled_paths = [
        path.relative_to(ROOT).as_posix()
        for path in engine_root.rglob("*")
        if "recieve" in path.name.lower()
    ]

    assert not misspelled_paths, "Receiving paths use the misspelling 'recieve': " + ", ".join(misspelled_paths)


def test_local_service_manager_uses_canonical_filename() -> None:
    service_manager = ROOT / "run.py"

    assert service_manager.is_file(), "Missing local service manager: run.py"
    assert not (ROOT / "run_tui.py").exists(), "Obsolete run_tui.py returned"
    assert "run_tui.py" not in service_manager.read_text(encoding="utf-8")


def test_automated_tests_live_under_the_tests_directory() -> None:
    production_roots = (
        ROOT / "Web",
        ROOT / "Scheduler",
        ROOT / "Handset_Server",
        ROOT / "gui" / "src",
    )
    test_suffixes = (".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")
    misplaced = [
        str(path.relative_to(ROOT))
        for production_root in production_roots
        for path in production_root.rglob("*")
        if path.is_file()
        and (path.name.startswith("test_") and path.suffix == ".py" or path.name.endswith(test_suffixes))
    ]

    assert not misplaced, "Automated tests must live under tests/: " + ", ".join(misplaced)


def test_static_assets_referenced_by_templates_exist() -> None:
    web_root = ROOT / "Web"
    static_root = web_root / "static"
    missing: list[str] = []

    for template in web_root.rglob("*.html"):
        source = template.read_text(encoding="utf-8")
        for relative_asset in STATIC_TEMPLATE_REFERENCE.findall(source):
            # The interface is built into the image, so a clean checkout does not have it.
            if relative_asset.startswith("neo/") and not (static_root / "neo").is_dir():
                continue
            if not (static_root / relative_asset).is_file():
                missing.append(f"{template.relative_to(ROOT)} -> {relative_asset}")

    assert not missing, "Templates reference missing static assets: " + ", ".join(missing)


def test_local_assets_referenced_by_stylesheets_exist() -> None:
    static_root = ROOT / "Web" / "static"
    missing: list[str] = []

    for stylesheet in static_root.rglob("*.css"):
        source = stylesheet.read_text(encoding="utf-8")
        for _, raw_reference in CSS_URL_REFERENCE.findall(source):
            reference = raw_reference.strip().split("?", 1)[0].split("#", 1)[0]
            if not reference or reference.startswith(("data:", "http:", "https:", "/")):
                continue
            if not (stylesheet.parent / reference).resolve().is_file():
                missing.append(f"{stylesheet.relative_to(ROOT)} -> {raw_reference.strip()}")

    assert not missing, "Stylesheets reference missing local assets: " + ", ".join(missing)
