"""Launch the reviewed V3 CLI with a wrapped existing transport, in this process.

No harness source files are edited. The existing CLI still owns credentials,
model selection, budgets, tools, execution and evaluation. Raw traces stay local.
"""
import argparse
from contextlib import nullcontext
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

if __package__:
    from .boundary_trace import ObservedTransport
    from .task_input_trace import attest, checked_file, blob, V3_COMMIT
    from .execution_trace import ExecutionObserver, workspace_factory
    from .responses_logging import ResponsesLogTransport
    from .streaming_transport import StreamingTransport, streaming_provider
else:
    from boundary_trace import ObservedTransport
    from task_input_trace import attest, checked_file, blob, V3_COMMIT
    from execution_trace import ExecutionObserver, workspace_factory
    from responses_logging import ResponsesLogTransport
    from streaming_transport import StreamingTransport, streaming_provider


def canonical_git_sources(source, files):
    """Allow Git text checkout CRLF only when it matches the pinned blob."""
    if source.get("origin") != "local_git_object_database":
        return files
    expected = {item["path"]: item["git_blob_sha"] for item in source["files"]}
    result = {}
    for path, raw in files.items():
        normalized = raw.replace(b"\r\n", b"\n")
        result[path] = normalized if blob(raw) != expected.get(path) and blob(normalized) == expected.get(path) else raw
    return result


def load_v3(root, manifest):
    root = Path(root).resolve()
    # Validate all reviewed executable/config bytes before importing private code.
    import json
    source = json.loads(Path(manifest).read_text(encoding="utf-8"))
    selected = {v["path"]: checked_file(root, v["path"]).read_bytes() for v in source["files"]
                if Path(v["path"]).suffix in {".py", ".json"} or Path(v["path"]).name == "Dockerfile"}
    attest(manifest, V3_COMMIT, canonical_git_sources(source, selected))
    sys.path.insert(0, str(root / "science_agent_v3"))
    spec = importlib.util.spec_from_file_location("observed_v3_cli", root / "science_agent_v3/cli.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def manifest_from_git(root, *, commit=V3_COMMIT):
    """Generate private attestation metadata from an already available commit."""
    result = subprocess.run(["git", "ls-tree", "-r", "-z", commit, "--",
                             "science_agent_v3", "science_agent_v2", "kamp_rq2"],
                            cwd=root, capture_output=True, check=True, timeout=10)
    files = []
    for item in result.stdout.split(b"\0"):
        if not item:
            continue
        info, name = item.split(b"\t", 1)
        path = name.decode("utf-8")
        if Path(path).suffix in {".py", ".json"} or Path(path).name == "Dockerfile":
            files.append({"path": path, "git_blob_sha": info.decode().split()[2]})
    if not {"science_agent_v3/cli.py", "science_agent_v2/runner.py", "science_agent_v2/sandbox.py"} <= {v["path"] for v in files}:
        raise ValueError("Reviewed V3 files are not available in that local Git commit")
    return {"commit": commit, "files": files, "origin": "local_git_object_database"}


def attach_cli(module, directory, *, execution=True, platform_logs=True):
    """The actual attachment point: replace only the injected transport argument."""
    original = module.run_episode
    def observed_episode(**kwargs):
        observer = ObservedTransport(kwargs["transport"], directory,
                                     run_manifest=kwargs["output"] / "run_manifest.json")
        if isinstance(kwargs["transport"], StreamingTransport):
            kwargs["transport"].bind_trace(observer)
        enable_logs = platform_logs and kwargs.get("origin") == "luna"
        logging_transport = ResponsesLogTransport(observer, platform_logs=enable_logs,
            stream=isinstance(kwargs["transport"], StreamingTransport))
        changed = dict(kwargs, transport=logging_transport)
        executor = None
        if execution:
            executor = ExecutionObserver(Path(directory).with_name(Path(directory).name + "-execution"), observer)
            changed["workspace_factory"] = workspace_factory(kwargs["workspace_factory"], executor)
        try:
            return original(**changed)
        finally:
            if executor:
                executor.close()
            observer.close()
            # One private entry point for importing the run's related journals.
            try:
                base = Path(directory).parent
                manifest = {"schema": "trace-bundle/1", "run_id": observer.run_id,
                            "transport_events": str(Path(directory).name + "/events.jsonl"),
                            "execution_events": str(Path(directory).name + "-execution/events.jsonl") if execution else None,
                            "harness_events": os.path.relpath(kwargs["output"] / "events.jsonl", base).replace(os.sep, "/"),
                            "raw_bodies": "private_local_only",
                            "responses_logs_policy": "platform_logs" if enable_logs else "preserve",
                            "responses_logs_receipt": Path(directory).name + ".responses-logs.json"}
                with Path(directory).with_name(Path(directory).name + ".bundle.json").open("x", encoding="utf-8") as handle:
                    json.dump(manifest, handle, ensure_ascii=False, indent=2)
                receipt = {"schema": "responses-logs/1", "run_id": observer.run_id,
                           "policy": manifest["responses_logs_policy"], "calls": logging_transport.receipts,
                           "hosted_ui": "not_verified", "storage_verification": "not_retrieved"}
                with Path(directory).with_name(Path(directory).name + ".responses-logs.json").open("x", encoding="utf-8") as handle:
                    json.dump(receipt, handle, ensure_ascii=False, indent=2)
            except (OSError, TypeError, ValueError):
                print("Could not save trace bundle index; inspect the individual journals.", file=sys.stderr)
    module.run_episode = observed_episode
    return original


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v3-root", required=True, type=Path)
    parser.add_argument("--source-manifest", type=Path,
                        help="Optional existing manifest; otherwise verify the reviewed local Git commit")
    parser.add_argument("--trace-out", required=True, type=Path)
    parser.add_argument("--model-only", action="store_true", help="Disable workspace observation")
    parser.add_argument("--stream", action="store_true", help="Use one streaming HTTP request and record every SSE frame")
    parser.add_argument("--preserve-response-settings", action="store_true",
                        help="Keep original store/summary settings; default configures Responses Logs for live Luna")
    parser.add_argument("v3_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    forwarded = args.v3_args[1:] if args.v3_args[:1] == ["--"] else args.v3_args
    manifest = args.source_manifest
    if manifest is None:
        manifest = args.trace_out.with_name(args.trace_out.name + ".source-manifest.json")
        manifest.parent.mkdir(parents=True, exist_ok=True)
        data = manifest_from_git(args.v3_root)
        with manifest.open("x", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
    module = load_v3(args.v3_root, manifest)
    original = attach_cli(module, args.trace_out, execution=not args.model_only,
                          platform_logs=not args.preserve_response_settings)
    try:
        with streaming_provider(module.v2) if args.stream else nullcontext():
            return module.cli(forwarded)
    finally:
        module.run_episode = original


if __name__ == "__main__":
    raise SystemExit(main())
