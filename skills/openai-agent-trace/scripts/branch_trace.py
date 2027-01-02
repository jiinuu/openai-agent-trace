"""Offline evidence for single-tool, synchronous agent runs. No network calls."""
import hashlib
import json
import re

SECRET = re.compile(r"\b(?:sk-(?:proj-|svcacct-|admin-)?|ghp_|github_pat_|vcp_)[\w-]{16,}")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(x):
    return hashlib.sha256(x if isinstance(x, bytes) else x.encode()).hexdigest()


def indexed(rows, key):
    result = {}
    for x in rows:
        require(x[key] and x[key] not in result, "missing or duplicate " + key)
        result[x[key]] = x
    return result


def inspect_input(payload, parts, *, expected_payload_sha256=None):
    """Find ordered label/value blocks in a text input. Ranges are UTF-8 bytes.

    parts is a sequence of (source, label, exact_value) from the input builder.
    Supply labels and values independently of the recorded request.
    """
    text = payload["input"]
    require(isinstance(text, str), "expected a string input")
    payload_hash = sha(canonical(payload))
    if expected_payload_sha256 is not None:
        require(payload_hash == expected_payload_sha256, "unexpected payload")
    blocks, cursor = {}, 0
    for source, label, value in parts:
        require(source and source not in blocks and label, "empty or duplicate source / empty label")
        marker = label + "\n\n"
        require(text.count(marker) == 1, "absent or ambiguous marker")
        start = text.index(marker, cursor) + len(marker)
        cursor = start + len(value)
        require(text[start:cursor] == value and (cursor == len(text) or text.startswith("\n\n", cursor)),
                "changed input section")
        blocks[source] = dict(start_byte=len(text[:start].encode()), end_byte=len(text[:cursor].encode()),
                              sha256=sha(value))
    return dict(input_sha256=sha(text), payload_sha256=payload_hash, blocks=blocks)


def observe(events, requests, responses):
    """Only actual Runner events count as actions. A repeated delivery is not an execution."""
    calls = {}
    for rid, row in responses.items():
        for c in row.get("output") or []:
            if c.get("type") == "function_call":
                require(c["call_id"] not in calls, "duplicate tool call")
                calls[c["call_id"]] = (rid, c)
    actions, links, gaps = {}, [], []
    last_result = {}
    for e in events:
        if e["event"] != "tool":
            continue
        eid, rid = e["event_id"], e["request_id"]
        require(rid in requests and eid not in actions, "tool without request or duplicate event")
        result = e["result"]
        matches = [k for k,(r,c) in calls.items() if r == rid and c["name"] == e["name"]
                   and json.loads(c["arguments"]) == e["args"]]
        if len(matches) != 1:
            gaps.append({"event_id":eid, "reason":"unmatched_tool_call"})
        result_hash = sha(canonical({k:v for k,v in result.items() if k != "elapsed_seconds"}))
        repeated_result_of = None
        if result.get("status") == "ok" and result.get("stdout"):
            repeated_result_of = last_result.get(result_hash)
            last_result[result_hash] = eid
        actions[eid] = dict(output_hash=result_hash if result.get("stdout") and result.get("status")=="ok" else None, same_output_as=repeated_result_of,event_id=eid, producer_call_id=rid, tool=e["name"], status=result.get("status"),
                            provider_tool_call_id=matches[0] if len(matches)==1 else None,
                            occurred_at=e["timestamp"], args_sha256=sha(canonical(e["args"])),
                            result_sha256=sha(canonical(result)), deliveries=0)
    order = {r:i for i,r in enumerate(requests)}
    for rid, row in requests.items():
        if rid not in responses:
            gaps.append({"request_id":rid, "reason":"no_response"})
        items = row["payload"]["input"]
        if not isinstance(items, list):
            continue
        for i, item in enumerate(items):
            if item.get("type") != "function_call_output":
                continue
            value = json.loads(item["output"])
            a = actions.get(value["event_id"])
            require(a and a["provider_tool_call_id"] == item["call_id"] and item["call_id"]
                    and order[a["producer_call_id"]] < order[rid]
                    and sha(canonical(value["tool_result"])) == a["result_sha256"], "broken tool link")
            links.append(dict(consumer_call_id=rid, producer_call_id=a["producer_call_id"],
                              source_event_id=a["event_id"], provider_tool_call_id=item["call_id"],
                              input_pointer="/input/" + str(i), feedback_sha256=sha(SECRET.sub("[REDACTED_CREDENTIAL]",canonical(item["output"]))),
                              repeated=bool(a["deliveries"])))
            a["deliveries"] += 1
    for provider_id, (rid, _) in calls.items():
        if not any(a["provider_tool_call_id"]==provider_id for a in actions.values()):
            gaps.append({"request_id":rid, "reason":"no_matching_tool_event"})
    return dict(actions=list(actions.values()), call_feedback_link=links, gaps=gaps)


def link_files(result, rows, manifest, initial_files):
    """Associate observed file versions with the action and its actual consumers."""
    actions = {a["producer_call_id"]:a for a in result["actions"]}
    order={rid:i for i,rid in enumerate(actions)}
    exposed = {}
    for link in result["call_feedback_link"]:
        exposed.setdefault(link["producer_call_id"], []).append(link["consumer_call_id"])
    versions, reads, seen = {}, {}, set()
    report = {"status":"not_recorded" if rows is None else "observed",
              "records":[], "issues":[], "observer_ns":0}
    result["file_trace"] = report
    if rows is None:
        return
    for row in rows:
        require(row["schema"]=="file-access/1" and row["run_id"]==manifest["run_id"], "file run mismatch")
        rid = row["request_id"]
        a = actions.get(rid)
        direct = a and a["args_sha256"]==row["args_sha256"] and a["tool"]==row["tool"]
        actor = "setup" if rid is None else ("agent_tool" if direct else "runner_internal")
        if direct:
            seen.add(rid)
        report["observer_ns"] += row["observer_ns"]
        for reason in row["issues"]:
            report["issues"].append(dict(request_id=rid,reason=reason))
        if rid and not a:
            report["issues"].append(dict(request_id=rid,reason="unlinked_tool"))
        record = dict(row, actor=actor, event_id=a["event_id"] if a else None,
                      output_in_requests=exposed.get(rid,[]) if direct else [])
        report["records"].append(record)
        if direct:
            a.setdefault("file_record_indexes",[]).append(len(report["records"])-1)
        for f in row["files"]:
            path = f["path"]
            key = (row["workspace_id"],path)
            before, after = f["before"],f["after"]
            previous = versions.get(key)
            origin = "unknown"
            if path.startswith("/input/") and before and manifest["public_sha256"].get(path[7:])==before:
                origin = "task_input"
            elif before and previous and previous[0]==before:
                origin = previous[1]
                f["source_event_id"] = previous[2]
            f["origin_before"] = origin
            if f["change"]!="unchanged" or f["write"]:
                if not after:
                    versions.pop(key,None)
                else:
                    kind = actor
                    if actor=="setup" and path.startswith("/work/") and path[6:] in initial_files:
                        kind = "parent_candidate" if sha(initial_files[path[6:]])==after else "unverified_setup"
                    versions[key]=(after,kind,a["event_id"] if a else None)
                f["origin_after"] = versions.get(key,(None,"unknown",None))[1]
            if not (direct and f["access"]):
                continue
            if not before or f["write"] or f["change"]!="unchanged":
                f["read_version"]="ambiguous"
                continue
            f["read_version"]=before
            if (key,before) in reads:
                prior=reads[key,before]
                f["previous_read_event_id"]=prior["event_id"]
                f["prior_output_in_requests"]=[k for k in exposed.get(prior["producer_call_id"],[])
                                                   if k in order and order[k]<=order[rid]]
                f["same_output_as_previous_read"] = bool(a["output_hash"] and a["output_hash"]==prior["output_hash"])
            reads[key,before]=a
    for rid,a in actions.items():
        if rid not in seen and a["tool"] in {"read_file","write_file","execute_shell","execute_python","list_files"}:
            report["issues"].append(dict(request_id=rid,reason="missing_file_trace"))
    if not rows or report["issues"]:
        report["status"]="partial"
