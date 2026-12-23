# Web engine

Business operations for Warehouse Together.

## Responsibilities

- Enforce warehouse business rules.
- Coordinate model changes.
- Return domain results or raise domain errors.

## Dependency direction

Engine modules may depend on models and shared infrastructure.

They must not import Flask routes, admin views, GUI modules, or other
presentation-layer code.

HTTP validation and response formatting belong in `Web.api`.
