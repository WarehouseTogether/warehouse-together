# Scheduler Daemon

The scheduler daemon handles periodic background tasks, automatically authenticating with the main web application.

## Configuration

The scheduler loads configuration from environment variables, typically stored in the root `.env` file:

```bash
SCHEDULER_API_KEY=your-api-key-here
WEB_BASE_URL=http://localhost:5002
```

## Running the Daemon

```bash
python -m Scheduler.run_daemon
```

## Security

- API keys are created during installation and stored in `.env`.
- The daemon uses these keys for all internal API calls.
- If authentication fails, confirm that the Web and Scheduler services receive
  the same `SCHEDULER_API_KEY` value from `.env`, then restart both services.
