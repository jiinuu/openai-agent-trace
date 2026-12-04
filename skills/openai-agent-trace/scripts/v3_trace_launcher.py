"""Launch the reviewed V3 CLI with a wrapped existing transport, in this process.

No harness source files are edited. The existing CLI still owns credentials,
model selection, budgets, tools, execution and evaluation. Raw traces stay local.
"""
import argparse
import importlib.util
from pathlib import Path
import sys

if __package__:
    from .boundary_trace import ObservedTransport
    from .task_input_trace import attest, checked_file, V3_COMMIT
else:
    from boundary_trace import ObservedTransport
    from task_input_trace import attest, checked_file, V3_COMMIT


def load_v3(root, manifest):
    root = Path(root).resolve()
    # Validate all reviewed executable/config bytes before importing private code.
    import json
    source = json.loads(Path(manifest).read_text(encoding="utf-8"))
    selected = {v["path"]: checked_file(root, v["path"]).read_bytes() for v in source["files"]
                if Path(v["path"]).suffix in {".py", ".json"}}
    attest(manifest, V3_COMMIT, selected)
    sys.path.insert(0, str(root / "science_agent_v3"))
    spec = importlib.util.spec_from_file_location("observed_v3_cli", root / "science_agent_v3/cli.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def attach_cli(module, directory):
    """The actual attachment point: replace only the injected transport argument."""
    original = module.run_episode
    def observed_episode(**kwargs):
        observer = ObservedTransport(kwargs["transport"], directory,
                                     run_manifest=kwargs["output"] / "run_manifest.json")
        changed = dict(kwargs, transport=observer)
        try:
            return original(**changed)
        finally:
            observer.close()
    module.run_episode = observed_episode
    return original


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v3-root", required=True, type=Path)
    parser.add_argument("--source-manifest", required=True, type=Path)
    parser.add_argument("--trace-out", required=True, type=Path)
    parser.add_argument("v3_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    forwarded = args.v3_args[1:] if args.v3_args[:1] == ["--"] else args.v3_args
    module = load_v3(args.v3_root, args.source_manifest)
    original = attach_cli(module, args.trace_out)
    try:
        return module.cli(forwarded)
    finally:
        module.run_episode = original


if __name__ == "__main__":
    raise SystemExit(main())
