# Host integrations · 0.6.3

These helpers run on the host. Install the extended skill and add its directory to the application import path. They do not start a service or enable remote uploads.

## Read an existing Responses POST

Use this for a synchronous provider that already handles credentials, timeouts, retries and usage. The provider must request `stream=true` and return a binary line iterator with HTTP headers. The timer starts immediately before sending the request.

```python
from time import perf_counter_ns
from scripts.streaming_transport import read_stream

def receive(opener, request, timeout, observer):
    started = perf_counter_ns()
    with opener.open(request, timeout=timeout) as response:
        return read_stream(response, timeout, observer.stream_record, started_ns=started)
```

Bind the observer to the current call ID before opening the request. Use a callback that handles its own storage errors. It receives `stream_receipt` for parsed frames and `stream_end` on normal return or a handled interruption. HTTP errors before reading remain with the caller. The helper makes no request of its own.

Count usage once from the terminal response. Check its status before accepting output. A missing terminal raises an error. Never retry a billed request merely to obtain a trace. Preserve the private event journal and delta file together. [Responses streaming](https://developers.openai.com/api/docs/guides/streaming-responses)

## Observe a Docker workspace

```python
from pathlib import Path
from scripts.docker_watch import DockerWatch

watch = DockerWatch(Path(private_run_dir) / "docker", "run")
try:
    watch.register(name, full_container_id, run_id, environment_event_id)
    run_existing_task()
finally:
    try:
        watch.closing(name)  # only when the harness requests cleanup
        existing_cleanup()
    finally:
        watch.close()
```

Wrap observer calls in the host's error guard so a logging error cannot skip task cleanup. Use a private directory and an existing host Docker context. Never mount the Docker socket in an agent container. Register only full IDs owned by this run. A background thread queries the daemon while a registered container is active. The journal stores selected action metadata without command strings. Sort by event time.

Check `health.json` for missing lifecycle events. Exit 137 alone cannot distinguish cleanup from memory pressure. Look for `oom` and workspace cleanup evidence separately. [Docker events](https://docs.docker.com/reference/cli/docker/system/events/) retains limited history. After interruption, `recover_tail` can reconcile retained events from a private copy containing the matching execution environment journal and Docker events. It cannot recover expired history or Python stdout.

The skill supplies the helpers. A project's application adapter, storage and receiver remain separate integration decisions.
