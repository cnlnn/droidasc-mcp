"""Errors shared by supervised workers and their host without host imports."""


class DroidAscError(RuntimeError):
    """Raised when Droid ASC fails or violates an adapter limit."""


class SourceLineLimit(DroidAscError):
    """A whole line cannot fit in the line-oriented rendering."""


def response_limit():
    return {
        "status": "error",
        "code": "response_limit",
        "message": "DEX response exceeds budget; reduce limit or narrow the query",
    }


def page_bounds(offset, limit, maximum):
    if offset < 0:
        raise ValueError("offset must be zero or greater")
    if limit <= 0:
        raise ValueError("limit must be greater than zero")
    return offset, min(limit, maximum)
