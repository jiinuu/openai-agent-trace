"""Read-only, standard-library verification of the adjacent sample files."""
from pathlib import Path
from hashlib import sha256
import json


def main():
    root = Path(__file__).resolve().parent
    rows = [json.loads(line) for line in (root / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    health = json.loads((root / "health.json").read_text(encoding="utf-8"))
    assert health["closed"] and health["status"] == "ok"
    assert health["counts"]["write_errors"] == 0
    assert len({row["event_id"] for row in rows}) == len(rows)
    assert all(row["run_id"] == health["run_id"] for row in rows)
    bodies = {}
    for row in rows:
        if "body_ref" not in row:
            continue
        path = (root / row["body_ref"]).resolve()
        assert path.parent == root / "blobs" and not path.is_symlink()
        raw = path.read_bytes()
        assert len(raw) == row["body_bytes"]
        assert sha256(raw).hexdigest() == row["body_sha256"] == path.stem
        bodies[row["event_id"]] = json.loads(raw)
    requests = [row for row in rows if row["kind"] == "boundary_request"]
    responses = [row for row in rows if row["kind"] == "boundary_response"]
    assert len(requests) == len(responses) == health["counts"]["started"] == health["counts"]["completed"] == 2
    assert [row["call_id"] for row in requests] == [row["call_id"] for row in responses]
    assert len(bodies) == len(list((root / "blobs").glob("*.json"))) == 4
    first_response = bodies[responses[0]["event_id"]]
    first_tool = next(item for item in first_response["output"] if item["type"] == "function_call")
    second_request = bodies[requests[1]["event_id"]]
    delivered = [item for item in second_request["input"] if item.get("type") == "function_call_output"]
    assert len(delivered) == 1 and delivered[0]["call_id"] == first_tool["call_id"]
    links = [row for row in rows if row["kind"] == "feedback_in_transport_input"]
    assert len(links) == 1
    assert links[0]["provider_tool_call_id"] == first_tool["call_id"]
    assert links[0]["producer_call_id"] == requests[0]["call_id"]
    assert links[0]["call_id"] == requests[1]["call_id"]
    print(json.dumps(dict(status="verified", events=len(rows), blobs=len(bodies),
                         model_responses=2, feedback_links=1, write_errors=0)))


if __name__ == "__main__":
    main()
