"""Offline trade-off checks and an optional real V3 CLI / local HTTP fixture.

No external model, actual Docker, manufacturing training or final evaluation.
All generated bodies are private local evidence, not distributable skill assets.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import threading
import time
from unittest.mock import patch

if __package__:
    from .boundary_trace import ObservedTransport, audit_boundary, encoded, read_body, TraceLog
    from .v3_trace_launcher import attach_cli, load_v3
else:
    from boundary_trace import ObservedTransport, audit_boundary, encoded, read_body, TraceLog
    from v3_trace_launcher import attach_cli, load_v3


def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def render_first_request(directory, out, *, fixture=False):
    directory = Path(directory)
    rows = [json.loads(s) for s in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    row = min((r for r in rows if r["kind"] == "boundary_request"), key=lambda r: int(r["call_id"].rsplit(":", 1)[1]))
    request = read_body(directory, row)
    text = request["input"] if isinstance(request.get("input"), str) else json.dumps(request.get("input"), ensure_ascii=False, indent=2)
    tools = request.get("tools", [])
    fence = "`" * max(4, max((len(x) + 1 for x in __import__('re').findall(r'`+', text)), default=4))
    banner = ("**실제 V3 CLI + 모의 HTTP 서버 검증 자료임. OpenAI 서버나 실제 모델을 호출한 결과는 아님.**" if fixture else
              "**기록 경계는 runner가 기존 전송 함수에 요청을 넘긴 지점임. 이 기록만으로 외부 서버 수신을 확정하지 않음.**")
    lines = ["# runner가 첫 호출에 넘긴 내용", "", banner, "",
             "runner가 만든 요청을 기존 전송 함수에 넘기는 바로 그 위치에서 기록함. 태스크 파일 준비 기록과 구분함.", "",
             "| 항목 | 실제 기록 |", "| --- | --- |",
             f"| 호출 ID | `{row['call_id']}` |", f"| 모델 설정 | `{request.get('model')}` |",
             f"| 추론 설정 | `{request.get('reasoning')}` |", f"| 응답 저장 설정 | `{request.get('store')}` — 기존 값 유지 |",
             f"| 출력 상한 | `{request.get('max_output_tokens')}` |", f"| 제공한 도구 수 | {len(tools)} |",
             "", "<details><summary>첫 호출의 지시문 전문 보기</summary>", "", fence + "text", text, fence,
             "", "</details>", "", "<details><summary>첫 호출에 제공한 도구 목록 보기</summary>", "",
             "| 이름 | 설명 |", "| --- | --- |"]
    for tool in tools:
        description = str(tool.get("description", "")).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{tool.get('name', tool.get('type'))}` | {description} |")
    lines.extend(["", "</details>", "", "CSV 전체가 첫 요청에 자동으로 들어가는 것은 아님. 지시문·도구 정의와 실제 데이터 파일 접근은 별개임.",
                  "", "원본 JSON은 같은 폴더의 `first-request.json`으로 보관함. 민감한 문자열 패턴은 마스킹할 수 있음."])
    out = Path(out)
    if out.exists() or out.with_name("first-request.json").exists():
        raise FileExistsError("Use a fresh rendering directory to preserve earlier views")
    with out.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    save(out.with_name("first-request.json"), request)


def benchmark(root, repetitions=7, calls=20):
    payload = {"model": "synthetic-only", "input": "synthetic-private-marker " + "x" * 65536, "store": False}
    response = {"id": "repeated-fixture-id", "status": "completed", "usage": {"total_tokens": 11}, "output": []}
    def transport(p, timeout):
        time.sleep(.002)
        return response
    off, on, cpus, off_cpus = [], [], [], []
    for repeat in range(repetitions):
        # Alternate order to reduce consistent warm-up/cache ordering bias.
        for enabled in ([False, True] if repeat % 2 == 0 else [True, False]):
            observer = ObservedTransport(transport, root / f"bench-{repeat}", run_id=f"bench-{repeat}", enabled=enabled)
            start, cpu = time.perf_counter_ns(), time.process_time_ns()
            for _ in range(calls):
                assert observer(payload, 1) is response
            observer.close()
            elapsed = time.perf_counter_ns() - start
            if enabled:
                on.append(elapsed)
                cpus.append(time.process_time_ns() - cpu)
            else:
                off.append(elapsed)
                off_cpus.append(time.process_time_ns() - cpu)
    naive = root / "naive-full-bodies.jsonl"
    with naive.open("wb") as stream:
        for _ in range(calls):
            stream.write(encoded({"request": payload, "response": response}) + b"\n")
    audit = audit_boundary(root / "bench-0")
    assert audit["status"] == "verified"
    return {"fixture": "64 KiB repeated request; fixed response; 2 ms simulated transport wait, no network",
            "repetitions": repetitions, "calls_per_repetition": calls,
            "off_wall_ms": [v / 1e6 for v in off], "on_wall_ms": [v / 1e6 for v in on],
            "median_off_ms": statistics.median(off) / 1e6, "median_on_ms": statistics.median(on) / 1e6,
            "median_added_ms_per_call": (statistics.median(on) - statistics.median(off)) / calls / 1e6,
            "on_cpu_ms": [v / 1e6 for v in cpus], "naive_body_bytes": naive.stat().st_size,
            "off_cpu_ms": [v / 1e6 for v in off_cpus],
            "median_added_cpu_ms_per_call": (statistics.median(cpus) - statistics.median(off_cpus)) / calls / 1e6,
            "observer_total_bytes": audit["disk_bytes"], "unique_body_files": len(list((root / 'bench-0/blobs').iterdir())),
            "identical_body_references_reused": audit["counts"]["reused_blobs"],
            "metric_series": len(audit["metric_series"]), "usage": audit["usage"],
            "slo": "not_set", "limitation": "not representative of live API latency; different JSON bodies and repeated prefixes are not deduplicated"}


def reliability(root):
    clean = root / "bench-0"
    cases = {}
    for name in ("missing-body", "corrupt-body", "duplicate-event", "truncated-journal"):
        target = root / name
        shutil.copytree(clean, target)
        if name == "missing-body":
            next((target / "blobs").iterdir()).unlink()
        elif name == "corrupt-body":
            with next((target / "blobs").iterdir()).open("ab") as stream:
                stream.write(b"corrupt")
        elif name == "duplicate-event":
            first = (target / "events.jsonl").read_text(encoding="utf-8").splitlines()[0]
            with (target / "events.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(first + "\n")
        else:
            with (target / "events.jsonl").open("a", encoding="utf-8") as stream:
                stream.write('{"incomplete":')
        cases[name] = audit_boundary(target)
        assert cases[name]["status"] == "degraded"
    observer = ObservedTransport(lambda p, t: {"id": "fault-fixture", "output": []}, root / "write-failure", run_id="write-failure")
    with patch.object(observer, "_blob", side_effect=OSError("synthetic disk failure")):
        value = observer({"input": "synthetic"}, 1)
    observer.close()
    cases["write-failure"] = audit_boundary(root / "write-failure") | {"original_return_preserved": value["id"] == "fault-fixture"}
    assert cases["write-failure"]["status"] == "degraded" and cases["write-failure"]["original_return_preserved"]
    path = root / "abrupt-exit"
    script = ("import sys,os;sys.path.insert(0," + repr(str(Path(__file__).parent)) + ");"
              "from boundary_trace import ObservedTransport;"
              "o=ObservedTransport(lambda p,t:os._exit(0)," + repr(str(path)) + ",run_id='abrupt-fixture');"
              "o({'input':'synthetic'},1)")
    subprocess.run([sys.executable, "-c", script], check=True, timeout=10)
    cases["abrupt-exit"] = audit_boundary(path)
    assert "unpaired_calls" in cases["abrupt-exit"]["issues"]
    return {name: {"detected": value["status"] == "degraded", "issues": value["issues"],
                   **({"original_return_preserved": value["original_return_preserved"]} if "original_return_preserved" in value else {})}
            for name, value in cases.items()}


def parallel_check(root):
    def run(index):
        folder = root / f"parallel-{index}"
        observer = ObservedTransport(lambda p, t: {"id": p["input"], "output": []}, folder, run_id=f"worker-{index}")
        for n in range(20):
            observer({"input": f"worker-{index}-call-{n}"}, 1)
        observer.close()
        report = audit_boundary(folder)
        assert report["status"] == "verified" and report["run_id"] == f"worker-{index}"
        return {"run_id": report["run_id"], "calls": report["calls"], "status": report["status"]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(run, range(4)))


def parallel_process_check(root):
    processes = []
    for i in range(4):
        script = ("import sys;sys.path.insert(0," + repr(str(Path(__file__).parent)) + ");"
                  "from boundary_trace import ObservedTransport;"
                  "o=ObservedTransport(lambda p,t:{'id':p['input'],'output':[]}," + repr(str(root / f'process-{i}')) +
                  ",run_id=" + repr(f'process-{i}') + ");"
                  "[o({'input':str(n)},1) for n in range(20)];o.close()")
        processes.append(subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE))
    for process in processes:
        _, error = process.communicate(timeout=15)
        assert process.returncode == 0, error.decode(errors="replace")
    reports = [audit_boundary(root / f"process-{i}") for i in range(4)]
    assert all(r["status"] == "verified" and r["calls"] == 20 for r in reports)
    return [{"run_id": r["run_id"], "calls": r["calls"], "status": r["status"]} for r in reports]


def python_demo(root):
    """Two harmless actual Python processes, separate from the V3 task fixture."""
    folder = root / "python-demo"
    folder.mkdir()
    trace = TraceLog(folder / "events.jsonl", "python-demo", "python-demo-1", "harmless-demo")
    examples = [("success_with_warning", "import sys; print('normal output'); print('warning only', file=sys.stderr)"),
                ("failure", "print('before failure'); raise ValueError('synthetic example')")]
    results = []
    for name, code in examples:
        with trace.span("python_execution", call_id=name) as (span_id, outcome):
            start = time.perf_counter_ns()
            try:
                completed = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10)
            finally:
                outcome["execution_ns"] = time.perf_counter_ns() - start
            result = {"status": "ok" if completed.returncode == 0 else "error", "exit_code": completed.returncode,
                      "stdout": completed.stdout, "stderr": completed.stderr}
            trace.body(span_id, code=code, stdout=result["stdout"], stderr=result["stderr"])
            outcome.update(status=result["status"], process_returncode=result["exit_code"])
            results.append({"case": name, **result, "execution_ms": outcome["execution_ns"] / 1e6})
    trace.finish("demo_complete")
    ends = [json.loads(s) for s in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()
            if json.loads(s)["kind"] == "span_end"]
    for row, end in zip(results, ends):
        row["scope_ms"] = end["elapsed_ms"]
        assert end["elapsed_ns"] >= end["execution_ns"] > 0
    assert results[0]["stderr"] and results[0]["exit_code"] == 0
    assert results[1]["exit_code"] != 0 and "ValueError" in results[1]["stderr"]
    return results


def v3_fixture(root, source, manifest):
    module = load_v3(source, manifest)
    from test_runner import MemoryWorkspace
    from contracts import load_contract
    from lifecycle import Intervention, ValidationLifecycle
    from tasks import load_task
    task_id = "kamp-diecasting-quality@v1"
    data = root / "v3-data"
    public = data / task_id / "public"
    public.mkdir(parents=True)
    (public / "train.csv").write_text("row_id,Shot,Product_Type,sensor,label\n1,1,A,0.1,0\n2,2,A,0.9,1\n3,1,A,0.2,0\n4,2,A,0.8,1\n", encoding="utf-8")
    (public / "test_inputs.csv").write_text("row_id,Shot,Product_Type,sensor\n5,3,A,0.5\n", encoding="utf-8")
    (public / "data_dictionary.md").write_text("SYNTHETIC fixture. label is public training truth; sensor is a synthetic number.", encoding="utf-8")
    save(public / "decision_report_schema.json", {"type": "object"})
    task = load_task(data, task_id)
    # Exercise V3's real contract construction before invoking its CLI.
    load_contract(task_id, task.card, public)
    bridge = {"requests": [], "responses": []}
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            bridge["requests"].append(body)
            n = len(bridge["requests"])
            result = {"id": f"fixture-http-response-{n}", "status": "completed", "usage": {"total_tokens": 20},
                      "output": [{"type": "reasoning", "summary": [{"type": "summary_text", "text": "Synthetic summary, not a real model."}]},
                                 {"type": "function_call", "name": "write_file", "call_id": f"fixture-tool-{n}",
                                  "arguments": json.dumps({"path": "note.txt", "content": f"synthetic note {n}"})}]}
            bridge["responses"].append(result)
            raw = encoded(result)
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers()
            self.wfile.write(raw)
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    module.credentials = lambda _: ("synthetic-not-an-api-key", "gpt-6-luna", f"http://127.0.0.1:{server.server_port}/responses")
    module.docker_image = lambda _: "memory-fixture-not-docker"
    module.DockerWorkspace = MemoryWorkspace
    config = root / "v3-config.json"
    save(config, {"condition": "A", "effort": "low", "limits": {"calls": 6}})
    output_rows = []
    try:
        for mode in ("off", "preserve", "platform_logs"):
            enabled = mode != "off"
            bridge["requests"].clear(); bridge["responses"].clear()
            run = root / ("v3-" + mode)
            observer_dir = root / ("v3-observer-platform" if mode == "platform_logs" else "v3-observer")
            original = attach_cli(module, observer_dir, platform_logs=mode == "platform_logs") if enabled else None
            args = ["run", "--data", str(data), "--task", task_id, "--image", "fixture", "--output", str(run),
                    "--config", str(config), "--transport", "luna", "--allow-live"]
            start = time.perf_counter_ns()
            try:
                exit_code = module.cli(args)
            finally:
                if original is not None:
                    module.run_episode = original
            elapsed = time.perf_counter_ns() - start
            events = [json.loads(s) for s in (run / "events.jsonl").read_text(encoding="utf-8").splitlines()]
            output_rows.append({"enabled": enabled, "exit_code": exit_code, "wall_ms": elapsed / 1e6,
                                "requests": copy.deepcopy(bridge["requests"]), "responses": copy.deepcopy(bridge["responses"]),
                                "events": events})
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=3)
    off, on, configured = output_rows
    assert off["requests"] == on["requests"] and off["responses"] == on["responses"]
    from_policy = (lambda p: {**p, "store": True,
                             "reasoning": {**p["reasoning"], "summary": "auto"}})
    assert configured["requests"] == [from_policy(p) for p in off["requests"]]
    assert configured["responses"] == off["responses"]
    platform_audit = audit_boundary(root / "v3-observer-platform", harness_events=configured["events"])
    assert platform_audit["status"] == "verified", platform_audit
    assert len(on["requests"]) == 6 and on["exit_code"] == off["exit_code"] == 1
    # This fixture deliberately ends at the call budget. It never submits/trains.
    audit = audit_boundary(root / "v3-observer", harness_events=on["events"])
    assert audit["status"] == "verified", audit
    request_rows = [json.loads(s) for s in (root / "v3-observer/events.jsonl").read_text(encoding="utf-8").splitlines()
                    if json.loads(s)["kind"] == "boundary_request"]
    for row, actual in zip(request_rows, on["requests"]):
        assert read_body(root / "v3-observer", row) == actual
    first_text = on["requests"][0]["input"]
    assert isinstance(first_text, str)
    assert json.dumps(task.card, ensure_ascii=False) in first_text
    assert json.dumps(task.card["evaluation_contract"], ensure_ascii=False) in first_text
    assert (public / "train.csv").read_text(encoding="utf-8") not in first_text
    render_first_request(root / "v3-observer", root / "first-request.md", fixture=True)
    save(root / "wire-fixture.private.json", {"requests": on["requests"], "responses": on["responses"]})
    return {"actual_v3_cli_used": True, "actual_run_episode_used": True, "network": "loopback_HTTP_only",
            "external_model_calls": 0, "docker_executions": 0, "python_task_executions": 0,
            "workspace": "existing MemoryWorkspace test fixture", "expected_stop": "call_limit, not a successful task trial",
            "on_off_requests_equal": True, "on_off_responses_equal": True, "calls_off": 6, "calls_on": 6,
            "platform_logs_requests": len(configured["requests"]),
            "platform_logs_only_expected_settings_changed": True, "platform_logs_audit": platform_audit,
            "off_wall_ms": off["wall_ms"], "on_wall_ms": on["wall_ms"], "audit": audit,
            "first_request": {"contains_original_full_card": True, "contains_evaluation_contract": True,
                              "contains_entire_training_csv": False, "tools": len(on["requests"][0]["tools"]),
                              "store": on["requests"][0]["store"], "reasoning": on["requests"][0].get("reasoning")}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--v3-root", type=Path)
    parser.add_argument("--source-manifest", type=Path)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=False)
    report = {"scope": "offline synthetic checks", "external_model_calls": 0,
              "benchmark": benchmark(args.out), "parallel": parallel_check(args.out),
              "parallel_processes": parallel_process_check(args.out), "python_demo": python_demo(args.out),
              "reliability": reliability(args.out)}
    if args.v3_root:
        if not args.source_manifest:
            parser.error("--source-manifest is required with --v3-root")
        report["v3"] = v3_fixture(args.out, args.v3_root, args.source_manifest)
    save(args.out / "verification.json", report)
    print(json.dumps({"report": str(args.out / 'verification.json'), "status": "verified_fixture_only"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
