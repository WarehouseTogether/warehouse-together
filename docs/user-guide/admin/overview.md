# Administration Overview

The Admin section provides tools for configuring the system, managing users, and overseeing background processes.

## Page Manager
Located at `#/admin/pages`, this tool allows you to:
- Organize pages into **Folders**.
- Manage **Page Versions** (rollback to previous designs).
- Set **Permissions** (which roles can see which pages).

## Labels & Printing
Manage your warehouse printers and label templates.
- **Printer Manager**: Add and configure network printers (ZPL supported).
- **Template Designer**: Create custom label designs visually.
- **Print Queue**: Monitor active and completed print jobs.

## Scheduler & Automations
- **Scheduler**: Configure recurring tasks like report generation or batch allocation.
- **Data Automations**: Set up triggers that run SQL when data changes in the database.

## Handset Processes
Manage the scripts that run on handheld devices.
- **Process Manager**: Enable/disable processes and manage their versions.
- **Workflow Designer**: A visual tool for building handset logic using nodes (Entry, Screen, Logic, API, Exit).

## Integration & Settings
- **API Keys**: Generate keys for external integrations.
- **API Schema**: View the interactive Swagger documentation for the system's REST APIs.
- **System Settings**: Configure global parameters like branding (Logo URL) and operational constants.
- **Logs**: View system logs for debugging and auditing.

## Operational setup and handover

Follow [warehouse setup](../warehouse-setup.md) for configuration order and opening-stock reconciliation. Agree [integration handoffs](../integrations.md) and [supervisor exception procedures](../../warehouse-processes/exceptions.md) before the site starts routine work.


## Inspection Profiles

Use **Configuration → Inspections** to edit questions, information/action steps and conditional branches. Configure inspection types and their default profiles, then product overrides where needed. See [inspection configuration](../../features/inspection-functionality-plan.md) for draft activation, deployment and current limits.
