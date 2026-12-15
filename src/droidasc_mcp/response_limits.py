"""Encoded-response ceilings at the worker protocol boundary."""

DEFAULT_RESPONSE_BYTES = 256 * 1024


def dex_response_cap(request):
    query = request["query"]
    if query.get("class_source_complete") is True:
        requested = (
            query.get("response_byte_limit")
            if request.get("prepared_root") and query.get("operation") == "get_class_source"
            else None
        )
        cap = (
            requested
            if type(requested) is int and requested >= DEFAULT_RESPONSE_BYTES
            else DEFAULT_RESPONSE_BYTES
        )
        return min(cap, request["max_output_bytes"])
    return DEFAULT_RESPONSE_BYTES
