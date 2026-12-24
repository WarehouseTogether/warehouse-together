# Scheduler service

The scheduler is a background service that repeats warehouse work, such as allocating orders and creating replenishment. This page is for whoever installs and runs the service, and for developers who add a job. To use the jobs from the screen, see [scheduled jobs](../../user-guide/admin/scheduled-jobs.md).

## How it works

- One process checks every second for jobs that are due and runs them in the background.
- Jobs are stored in the database, so they survive a restart.
- Each job repeats after a number of seconds. There is no time-of-day or calendar schedule.
- The next run is timed from the end of the last one. A job never overlaps itself.
- A resumed job waits one full interval. It does not catch up on missed runs.
- Many jobs do their work by calling the application's API with the scheduler's own key.

Run one scheduler only. Two would each run the same jobs.

## Settings

The installer writes these for you. A Docker Compose installation needs no changes.

| Variable | Used by | Meaning |
| --- | --- | --- |
| `SCHEDULER_API_KEY` | Web and scheduler | The shared key. Created during installation. Both services must have the same value. |
| `WEB_BASE_URL` | Scheduler | Where the scheduler finds the application. Compose sets `http://web:5002`. |
| `SCHEDULER_DAEMON_URL` | Web | Where the application finds the scheduler. |
| `SCHEDULER_DAEMON_HOST` | Scheduler | The address to listen on. The default is `127.0.0.1`. |
| `SCHEDULER_DAEMON_PORT` | Scheduler | The port. The default is `5001`. |

In Compose the scheduler listens on the internal network only. Do not publish its port.

### The scheduler's API key

The installation creates an API key called **Warehouse Together Scheduler** under **Admin → Integration → API Keys**. It has only the capabilities that the jobs need. Do not disable it, delete it or change its capabilities. If you do, jobs start to fail and the installation checks report a problem.

Treat the key as a password. Keep `.env` out of source control.

## Run it

Compose starts the service with the rest of the application:

```bash
docker compose ps scheduler
docker compose restart scheduler
docker compose logs --tail 100 scheduler
```

In a development checkout, start it from the repository root:

```bash
python -m Scheduler.run_daemon
```

The service refuses to start if its port is already in use.

## Check that it is healthy

`GET /scheduler/health` needs no key. It returns the status, the number of jobs and the number running now. It returns `503` when the scheduler has stopped. Every other route needs the key.

For the jobs themselves, open **Admin → Operations → Scheduler**. It shows the last 20 runs of each job, with the start time, whether the run was manual, and the type of error if it failed.

The run history is a file in the runtime state volume, not in the database. If the service stops during a run, that run is recorded as "Interrupted · outcome unknown". Check the affected records before you run the job again. See [logging](../../features/logging.md) for the scheduler log.

## Add your own job type

A task is a Python function in `Scheduler/tasks/`. You need a developer and a rebuilt application image.

This example calls the allocation API and has one setting:

```python
"""Allocate waiting orders."""

from Scheduler.decorators import scheduled_task
from Scheduler.utils import make_api_post_request


@scheduled_task(name="Example allocation", description="Runs the allocation queue once.")
def example_allocation(config=None):
    timeout = 60
    if config:
        timeout = config.get("timeout_seconds", default=60, type="Integer", description="How long to wait for the reply")
    return make_api_post_request(
        api_path="/api/allocations/executions",
        task_name_for_logging="Example allocation",
        success_return_message_prefix="Allocation finished",
        timeout=timeout,
        payload={"max_batches": 5},
    )
```

Follow these rules:

- Add the `@scheduled_task` decorator. Only decorated functions can be scheduled.
- Write each `config.get` call with literal values. The settings screen is built by reading the source.
- Use `Integer`, `Boolean` or `String` as the `type`. Add `options` for a fixed list.
- Make the task safe to run twice. A run can be interrupted after its work was saved.
- Raise an error, or return `{"success": False}`, when the work fails. Otherwise the run counts as a success.
- Do a limited amount of work in each run, so that one job does not hold up for a long time.

If the task calls a different API area, the scheduler's key may not have the capability. The call then returns `403`.

To put it into use:

1. Add the file to the source and rebuild the image, so that both the web and scheduler services have it.
2. Open **Admin → Scheduler** and press **New**.
3. Choose the function under **Function Reference**, enter an interval and press **Create Job**.
4. Press **Sync Library**, then set its values under **Configuration settings**.
5. Press **Run now** on a test system. Check the result under **Operations**.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| The Scheduler page cannot reach the service | Check that the `scheduler` container is running and healthy. |
| `401` in the scheduler or web log | The two services have different `SCHEDULER_API_KEY` values. Correct `.env`, then recreate both. |
| `503` from the scheduler's own routes | `SCHEDULER_API_KEY` is empty. |
| `403` in a job's history | The scheduler's API key has lost a capability, or a custom task needs one it does not have. |
| The service exits at once | Another process is using the port. |
| **Run now** shows an error but the job works | The page waits 5 seconds for an answer. The job carries on. Check its history. |
| A new function is not in the list | Check the decorator, and that the image was rebuilt. |

## Related guides

- [Scheduled jobs and data automations](../../user-guide/admin/scheduled-jobs.md)
- [Monitoring](../../user-guide/admin/monitoring.md)
- [Logging](../../features/logging.md)
- [Waves and allocation](../../warehouse-processes/outbound/waves-and-allocation.md)
