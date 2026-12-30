"""Explicit SSE transport for the reviewed synchronous V3 Responses runner.

One POST per call, no fallback or retry. Complete SSE frames are timestamped
as the client reads them. Only the terminal Response is returned to the runner.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import time
import urllib.error
import urllib.request


TERMINALS = {"response.completed", "response.incomplete", "response.failed"}


class StreamProtocolError(RuntimeError):
    pass


def frames(response):
    data = []
    for raw in response:
        line = raw.decode("utf-8").rstrip("\r\n")
        if not line:
            if data:
                yield "\n".join(data)
                data = []
        elif line.startswith("data:"):
            value = line[5:]
            data.append(value[1:] if value.startswith(" ") else value)
    # EOF does not dispatch an unterminated SSE frame.


def read_stream(response, timeout, record, *, started_ns=None):
    """Read one open HTTP response without owning the POST, retry or budget policy.

    The caller closes the response. record(kind, **values) receives provisional
    events immediately and one end marker. Never concatenate deltas into output.
    """
    started = previous = time.perf_counter_ns() if started_ns is None else started_ns
    count = 0
    terminal_type = failure = response_id = None
    try:
        if response.headers.get_content_type() != "text/event-stream":
            raise StreamProtocolError("Expected text/event-stream")
        for frame in frames(response):
            received_ns = time.perf_counter_ns()
            received_at = datetime.now(timezone.utc).isoformat()
            if (received_ns - started) / 1e9 > timeout:
                raise TimeoutError("Streaming response exceeded the call timeout")
            if frame == "[DONE]":
                break
            try:
                event = json.loads(frame)
            except ValueError:
                raise StreamProtocolError("Invalid SSE JSON") from None
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                raise StreamProtocolError("Missing SSE event type")
            observed = event.get("response") or {}
            if not isinstance(observed, dict):
                raise StreamProtocolError("Invalid response object")
            new_id = observed.get("id")
            if response_id and new_id and response_id != new_id:
                raise StreamProtocolError("SSE response identity changed")
            response_id = new_id or response_id
            count += 1
            record("stream_receipt", event=event, response_id=response_id,
                received_index=count, arrival_ns=received_ns-started, gap_ns=received_ns-previous,
                received_at=received_at)
            previous = received_ns
            if event["type"] in TERMINALS:
                terminal = observed
                if not terminal.get("id") or not isinstance(terminal.get("output"), list):
                    raise StreamProtocolError("Terminal Response missing id or output")
                terminal_type = event["type"]
                return terminal
            if event["type"] == "error":
                raise StreamProtocolError("SSE error event")
        raise StreamProtocolError("SSE ended without a terminal Response")
    except BaseException as error:
        failure = type(error).__name__
        raise
    finally:
        record("stream_end", received=count, status=terminal_type or "terminal_unobserved",
               response_id=response_id, error_type=failure, stream_ns=time.perf_counter_ns()-started)


class StreamingTransport:
    def __init__(self, key, endpoint, *, opener=None):
        self.key, self.endpoint = key, endpoint
        self.observer = None
        self.opener = opener or urllib.request.build_opener(NoRedirect())

    def bind_trace(self, observer):
        self.observer = observer

    def _record(self, kind, **values):
        if self.observer:
            self.observer.stream_record(kind, **values)

    def __call__(self, payload, timeout):
        if payload.get("stream") is not True:
            raise ValueError("Streaming transport requires stream=true at the observed boundary")
        request = urllib.request.Request(self.endpoint, data=json.dumps(payload, allow_nan=False).encode(),
            headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json",
                     "Accept": "text/event-stream"}, method="POST")
        started = time.perf_counter_ns()
        reading = False
        failure = None
        try:
            with self.opener.open(request, timeout=timeout) as response:
                self._record("http_response", http_status=response.status,
                             request_id=response.headers.get("x-request-id"),
                             headers_ns=time.perf_counter_ns() - started)
                reading = True
                return read_stream(response, timeout, self._record, started_ns=started)
        except urllib.error.HTTPError as error:
            failure = "HTTPError"
            raise RuntimeError(f"Responses API HTTP {error.code}") from None
        except urllib.error.URLError:
            failure = "URLError"
            raise RuntimeError("Responses API connection failed") from None
        except BaseException as error:
            failure = type(error).__name__
            raise
        finally:
            if not reading:
                self._record("stream_end", received=0, status="terminal_unobserved",
                             response_id=None, error_type=failure, stream_ns=time.perf_counter_ns()-started)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        return None


@contextmanager
def streaming_provider(module):
    original = module.provider
    module.provider = lambda key, endpoint: StreamingTransport(key, endpoint)
    try:
        yield
    finally:
        module.provider = original


def stream_report(rows, calls):
    result = []
    for call in calls:
        received = [r for r in rows if r.get("call_id") == call and r["kind"] == "stream_receipt"]
        ends = [r for r in rows if r.get("call_id") == call and r["kind"] == "stream_end"]
        seq = [r.get("sequence_number") for r in received]
        known = len(seq) > 0 and all(type(x) is int for x in seq)
        gaps = sum(max(0, b-a-1) for a, b in zip(seq, seq[1:])) if known else None
        duplicate = len(seq)-len(set(seq)) if known else None
        backwards = sum(b<a for a,b in zip(seq,seq[1:])) if known else None
        ordered = all(r.get("received_index") == i for i,r in enumerate(received,1))
        result.append({"call_id":call, "received":len(received), "sequence_gaps":gaps,
            "duplicate_receipts":duplicate, "out_of_order":backwards,
            "receipt_order_valid":ordered, "terminal":ends[-1]["status"] if len(ends)==1 else "terminal_unobserved",
            "end_count_matches":len(ends)==1 and ends[0]["received"]==len(received),
            "first_event_ms":received[0]["arrival_ns"]/1e6 if received else None,
            "last_event_ms":received[-1]["arrival_ns"]/1e6 if received else None})
    return result
