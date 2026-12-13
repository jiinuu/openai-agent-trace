"""Responses storage policy shared by SDK and existing-transport adapters.

No client, credential access, network request or retry is created here. The
configured request must pass through the existing observer before transmission.
"""
from __future__ import annotations

if __package__:
    from .streaming_transport import StreamingTransport
else:
    from streaming_transport import StreamingTransport


def configure_response_logging(params, *, platform_logs=True):
    """Copy only changed containers; preserve model, effort, mode and tools."""
    if not platform_logs:
        return params
    configured = {**params, "store": True}
    reasoning = params.get("reasoning")
    if isinstance(reasoning, dict) and reasoning.get("effort") != "none":
        configured["reasoning"] = {**reasoning, "summary": reasoning.get("summary") or "auto"}
    return configured


def response_log_fields(response):
    """Safe receipt metadata. A requested summary is not a returned summary."""
    output = response.get("output") or []
    fragments = sum(
        isinstance(part, dict) and part.get("type") == "summary_text"
        and isinstance(part.get("text"), str) and bool(part["text"].strip())
        for item in output if isinstance(item, dict) and item.get("type") == "reasoning"
        for part in item.get("summary") or []
    )
    return {"response_id": response.get("id"), "response_status": response.get("status"),
            "returned_store": response.get("store"), "summary_fragments": fragments,
            "summary_returned": fragments > 0}


class ResponsesLogTransport:
    """Apply policy, then call the observed original transport exactly once."""
    def __init__(self, transport, *, platform_logs=True, stream=None):
        self.transport = transport
        self.platform_logs = platform_logs
        # Only an SSE-aware reader can safely consume a streamed response.
        wire = getattr(transport, "transport", transport)
        self.stream = isinstance(wire, StreamingTransport) if stream is None else stream
        if self.stream and isinstance(wire, StreamingTransport) and hasattr(transport, "stream_record"):
            wire.bind_trace(transport)
        self.receipts = []

    def __call__(self, payload, timeout):
        actual = configure_response_logging(payload, platform_logs=self.platform_logs)
        if self.stream:
            actual = {**actual, "stream": True}
        reasoning = actual.get("reasoning") or {}
        receipt = {"call_number": len(self.receipts) + 1, "store_requested": actual.get("store"),
                   "stream_requested": actual.get("stream", False),
                   "summary_requested": reasoning.get("summary") if isinstance(reasoning, dict) else None,
                   "storage_verification": "not_retrieved", "transport_status": "started"}
        self.receipts.append(receipt)
        try:
            response = self.transport(actual, timeout)
        except BaseException as error:
            receipt.update(transport_status="error", error_type=type(error).__name__)
            raise
        receipt["transport_status"] = "returned"
        try:
            receipt.update(**response_log_fields(response))
        except Exception as error:
            receipt.update(metadata_status="unavailable", metadata_error_type=type(error).__name__)
        return response


def verify_stored_response(retrieve, response_id):
    """One read-back of an existing response, with no fallback or model call."""
    if not isinstance(response_id, str) or not response_id.startswith("resp_"):
        raise ValueError("Use an existing Responses API response ID")
    try:
        stored = retrieve(response_id)
    except Exception as error:
        return {"verified": False, "response_id": response_id,
                "error_type": type(error).__name__, "http_status": getattr(error, "code", None),
                "storage_verification": "retrieve_failed"}
    fields = response_log_fields(stored)
    matched = fields["response_id"] == response_id
    verified = matched and fields["returned_store"] is True
    return {**fields, "response_id_matches": matched, "verified": verified,
            "storage_verification": "retrieved" if verified else "retrieve_mismatch"}
