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

## Who owns what

- This catalog owns the process row: name, description, category, default menu path,
  settings definitions and flags.
- `deployment/engine_setup` owns every menu entry it supplies for a process: menu path,
  name, order, settings, category and groups. Sync does not write to the menu entries of
  those processes.
- For a process without a supplied menu entry, this catalog also owns the entry it created.

A process counts as changed by the site when its row differs from the last sync, or when
one of its supplied menu entries differs from what the engine setup recorded. Granting or removing one of the site's own groups does not count.

Settings nobody edited take the new defaults from the source. The engine setup takes over
the menu entry this catalog created for a process, unless the site has edited it.
