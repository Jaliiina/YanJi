"""Tolerate empty model annotations without weakening the public plan contract."""

from copy import deepcopy

from pydantic import ValidationError

from .contracts import AnalysisPlan


def parse_model_plan(body):
    """Discard only unknown null fields identified by the typed validator.

    Nonempty extras and invalid known values still need correction. Actual
    bindings and mappings are never pruned blindly; the response stays intact.
    """
    try:
        return AnalysisPlan.model_validate(body)
    except ValidationError as exc:
        empty_extras = [
            error["loc"]
            for error in exc.errors(include_url=False)
            if error["type"] == "extra_forbidden" and error.get("input") is None
        ]
        if not empty_extras:
            raise
        cleaned = deepcopy(body)
        for path in empty_extras:
            parent = cleaned
            for part in path[:-1]:
                parent = parent[part]
            del parent[path[-1]]
        return AnalysisPlan.model_validate(cleaned)
