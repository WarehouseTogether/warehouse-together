# Architecture Overview

Warehouse Together is designed with a monolithic core for simplicity, while allowing specialized services to handle background tasks and device communication.

## Core Components

- **Web Server (Flask)**: The central hub located in `Web/`. It handles page logic, data management, and exposes REST APIs.
- **GUI (React)**: A modern frontend located in `gui/`, built with Vite. It communicates with the Web Server and Handset Server.
- **Handset Server**: Powers handheld devices, managing authentication and executing process scripts in `Handset_Server/`.
- **Scheduler Daemon**: Runs background tasks like report generation and batch allocation. Located in `Scheduler/`.
- **Print Worker**: An optional Compose service implemented in `print_worker/` that manages communication with network printers.

## Data & Customization

- **Database**: Generated with SQLAlchemy, defined in `Web/models.py`.
- **Configurable Pages**: Many UI pages are defined in JSON/SQL, allowing users to customize views and forms without deep coding.
- **Python Processes**: Users can write their own handheld processes and scheduler scripts in Python.
