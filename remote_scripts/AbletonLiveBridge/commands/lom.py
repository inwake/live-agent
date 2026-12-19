from __future__ import annotations

import re

from ..errors import bad_request, object_not_found


MAX_PATH_SEGMENTS = 24
DEFAULT_MAX_ITEMS = 20
MAX_ITEMS_LIMIT = 200
MAX_STRING_LENGTH = 2000
_PRIMITIVES = (bool, int, float, complex, str, bytes)
_SEGMENT_SPLIT = re.compile(r"[\s/\.]+")
_HINT_FIELDS = ("name", "time", "value", "display_value", "index", "is_active")


def _is_int_segment(segment):
    body = segment[1:] if segment.startswith("-") else segment
    return body.isdigit()


def _is_sequence(value):
    if isinstance(value, (str, bytes, dict)):
        return False
    try:
        len(value)
    except Exception:
        return False
    return True


def _truncate(text):
    if len(text) > MAX_STRING_LENGTH:
        return text[:MAX_STRING_LENGTH] + "... [truncated]"
    return text


def _object_hint(value):
    """Probe a handful of common identity properties so previews are useful."""
    hint = {}
    for field in _HINT_FIELDS:
        try:
            prop = getattr(value, field)
        except Exception:
            continue
        if prop is None or isinstance(prop, _PRIMITIVES):
            if isinstance(prop, str):
                prop = _truncate(prop)
            elif isinstance(prop, bytes):
                prop = _truncate(repr(prop))
            hint[field] = prop
    return hint


def _summarize(value):
    if value is None or isinstance(value, _PRIMITIVES):
        if isinstance(value, str):
            return {"kind": "value", "value": _truncate(value)}
        if isinstance(value, bytes):
            return {"kind": "value", "value": _truncate(repr(value))}
        return {"kind": "value", "value": value}
    if _is_sequence(value):
        count = None
        item_type = None
        try:
            count = len(value)
            if count:
                item_type = type(value[0]).__name__
        except Exception:
            pass
        return {"kind": "list", "count": count, "item_type": item_type}
    summary = {"kind": "object", "type": type(value).__name__}
    hint = _object_hint(value)
    if hint:
        summary["hint"] = hint
    return summary


def _sequence_preview(value, max_items):
    preview = []
    truncated = False
    error = None
    try:
        count = len(value)
        for index in range(min(count, max_items)):
            preview.append(_summarize(value[index]))
        truncated = count > max_items
    except Exception as exc:
        error = str(exc)
    return preview, truncated, error


def _describe_properties(obj, requested=None, max_items=DEFAULT_MAX_ITEMS):
    if requested is not None:
        names = requested
    else:
        try:
            names = [name for name in dir(obj) if not name.startswith("_")]
        except Exception:
            names = []
    described = {}
    for name in names:
        if not isinstance(name, str) or name.startswith("_"):
            described[str(name)] = {
                "kind": "error",
                "message": "Private and non-string attributes are not readable",
            }
            continue
        try:
            value = getattr(obj, name)
        except Exception as exc:
            described[name] = {"kind": "error", "message": str(exc)}
            continue
        if callable(value):
            described[name] = {
                "kind": "callable",
                "note": "Methods are never invoked by this read-only tool",
            }
            continue
        summary = _summarize(value)
        if summary.get("kind") == "list" and requested is not None:
            preview, truncated, error = _sequence_preview(value, max_items)
            summary["preview"] = preview
            summary["preview_truncated"] = truncated
            if error:
                summary["preview_error"] = error
        described[name] = summary
    return described


def _resolve_root(segments, song, app):
    if segments and segments[0] in ("live_set", "song"):
        return song, segments[1:], "live_set"
    if segments and segments[0] in ("live_app", "app", "application"):
        if app is None:
            raise bad_request("Application root is unavailable in this bridge", {"root": segments[0]})
        return app, segments[1:], "live_app"
    return song, segments, "live_set"


def query_lom(song, params, app=None):
    """Read-only inspector for arbitrary LOM paths.

    Navigation is restricted to attribute access and integer indexing; methods
    are never invoked, and nothing is ever assigned. Paths use the canonical
    Max/M4L grammar documented in docs/vendor/cycling74_lom_live_current,
    e.g. "live_set tracks 2 devices 4" or "live_set cue_points".
    """
    raw_path = params.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise bad_request("path must be a non-empty string", {"path": raw_path})
    requested = params.get("properties")
    if requested is not None:
        if not isinstance(requested, list) or not all(isinstance(name, str) for name in requested):
            raise bad_request("properties must be a list of strings", {"properties": requested})
    max_items = params.get("max_items", DEFAULT_MAX_ITEMS)
    try:
        max_items = int(max_items)
    except Exception:
        raise bad_request("max_items must be an integer", {"max_items": params.get("max_items")})
    max_items = max(1, min(max_items, MAX_ITEMS_LIMIT))

    segments = [segment for segment in _SEGMENT_SPLIT.split(raw_path.strip()) if segment]
    if not segments:
        raise bad_request("path contained no segments", {"path": raw_path})
    if len(segments) > MAX_PATH_SEGMENTS:
        raise bad_request(
            "path has too many segments",
            {"segments": len(segments), "limit": MAX_PATH_SEGMENTS},
        )

    obj, remaining, root_name = _resolve_root(segments, song, app)
    resolved = [root_name]
    for segment in remaining:
        if _is_int_segment(segment):
            if not _is_sequence(obj):
                raise bad_request(
                    "Integer index applied to a non-sequence object",
                    {"resolved": " ".join(resolved), "segment": segment, "type": type(obj).__name__},
                )
            index = int(segment)
            try:
                obj = obj[index]
            except Exception:
                count = None
                try:
                    count = len(obj)
                except Exception:
                    pass
                raise object_not_found(
                    "Index out of range",
                    {"resolved": " ".join(resolved), "segment": segment, "count": count},
                )
        else:
            if segment.startswith("_"):
                raise bad_request("Private attributes are not readable", {"segment": segment})
            try:
                value = getattr(obj, segment)
            except AttributeError:
                raise object_not_found(
                    "Attribute does not exist on this LOM object",
                    {"resolved": " ".join(resolved), "segment": segment, "type": type(obj).__name__},
                )
            except Exception as exc:
                raise bad_request(
                    "Reading this attribute raised an error",
                    {"resolved": " ".join(resolved), "segment": segment, "error": str(exc)},
                )
            if callable(value):
                raise bad_request(
                    "Path resolves to a method; this tool is read-only and never calls methods",
                    {"resolved": " ".join(resolved), "segment": segment},
                )
            obj = value
        resolved.append(segment)

    result = {
        "path": " ".join(resolved),
        "resolved_type": type(obj).__name__,
        "object": _summarize(obj),
        "read_only": True,
    }
    if _is_sequence(obj):
        preview, truncated, error = _sequence_preview(obj, max_items)
        result["items_preview"] = preview
        result["items_truncated"] = truncated
        if error:
            result["items_error"] = error
    elif obj is not None and not isinstance(obj, _PRIMITIVES):
        result["properties"] = _describe_properties(obj, requested=requested, max_items=max_items)
    return result
