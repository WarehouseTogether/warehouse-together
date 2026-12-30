# Handset Process Catalog

This package keeps handset process setup repeatable for new installs.

The process source stays in `Handset_Server/Handset/Processes`. The catalog sync
discovers process metadata from each Python file and writes the database rows
needed by the handset menu:

- `engine.handset_processes`
- `engine.handset_process_installs`
- `engine.roles_handset_process_installs`
- `engine.handset_process_catalog_state`

Run from `Handset_Server`:

```bash
python -m process_catalog discover
python -m process_catalog sync
python -m process_catalog sync --apply
```

To see the screens and flow derived from process source (read-only, nothing is
run or written):

```bash
python -m process_catalog flow --summary
python -m process_catalog flow Move/bin_to_bin_move.py
python -m process_catalog flow Move/bin_to_bin_move.py --mermaid
```

Adding a new handset process should only require adding a Python file with a
`start(...)` function and the standard metadata constants:

```python
__name__ = "Receive Purchase Order"
__description__ = "Receive a purchase order from the handset"
__default_handset_path__ = "Receive/1. Receive Purchase Order"
```

Optional constants:

- `__category__`
- `__process_key__`
- `__default_roles__`
- `__is_library__`
- `__active__`

Daily processes default to `admin`, `superuser`, `operative` and `stock_control`.
Counts, adjustments and QC explicitly omit `operative`; privileged installation
variants can have narrower grants. Declare `__default_roles__` for any new
process that is not ordinary daily work. Custom group grants are preserved by
sync and included in its recorded metadata hash. Conflicting local settings
continue to require review.

`settings_reader.py` reads the settings, here and for **Refresh From Script**.
Sync adds missing settings to every process, including one that keeps local
changes, and never changes a saved value. The recorded hash covers only the
settings that releases up to 1.1.0 could read, so that a setting added to a
script is not an upgrade conflict. Installs listed in
`deployment/engine_setup/manifest.json` get their missing settings from the
engine setup sync.
