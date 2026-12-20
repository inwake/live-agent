from __future__ import annotations

from ..errors import bad_request, object_not_found, unsupported_operation
from ..serializers import (
    normalize_note_payload,
    normalize_warp_markers,
    safe_get,
    serialize_clip,
)
from .resolvers import resolve_arrangement_clip, resolve_track


ARRANGEMENT_TIME_LIMIT = 1576800.0
NOTE_FIELDS = (
    "pitch",
    "start_time",
    "duration",
    "velocity",
    "mute",
    "probability",
    "velocity_deviation",
    "release_velocity",
)
NOTE_REQUIRED_FIELDS = ("pitch", "start_time", "duration")
NOTE_DEFAULTS = {
    "velocity": 100,
    "mute": False,
    "probability": 1.0,
    "velocity_deviation": 0,
    "release_velocity": 64,
}


def _clip_type(clip):
    if safe_get(clip, "is_midi_clip"):
        return "midi"
    if safe_get(clip, "is_audio_clip"):
        return "audio"
    return "unknown"


def _dry_run(params):
    value = params.get("dry_run", True)
    if not isinstance(value, bool):
        raise bad_request("dry_run must be a boolean", {"dry_run": value})
    return value


def _preview(operation, target, dry_run, changes=None, warnings=None, limitations=None):
    return {
        "dry_run": dry_run,
        "operation": operation,
        "target": target,
        "valid": True,
        "changes": changes or [],
        "warnings": warnings or [],
        "limitations": limitations or [],
    }


def _as_float(params, name, *, minimum=None, maximum=None, required=True):
    if name not in params or params.get(name) is None:
        if required:
            raise bad_request("%s is required" % name, {"field": name})
        return None
    try:
        value = float(params.get(name))
    except Exception:
        raise bad_request("%s must be numeric" % name, {"field": name, "value": params.get(name)})
    if minimum is not None and value < minimum:
        raise bad_request("%s is below the allowed range" % name, {"field": name, "value": value})
    if maximum is not None and value > maximum:
        raise bad_request("%s is above the allowed range" % name, {"field": name, "value": value})
    return value


def _as_int(value, field, *, minimum=None, maximum=None):
    try:
        if isinstance(value, bool):
            raise ValueError
        result = int(value)
    except Exception:
        raise bad_request("%s must be an integer" % field, {"field": field, "value": value})
    if result != value and isinstance(value, float):
        raise bad_request("%s must be an integer" % field, {"field": field, "value": value})
    if minimum is not None and result < minimum:
        raise bad_request("%s is below the allowed range" % field, {"field": field, "value": result})
    if maximum is not None and result > maximum:
        raise bad_request("%s is above the allowed range" % field, {"field": field, "value": result})
    return result


def _note_specifications(notes):
    """Convert validated note dicts into Live.Clip.MidiNoteSpecification objects.

    Live's add_new_notes expects an iterable of MidiNoteSpecification; passing a
    dict makes Boost.Python iterate its string keys, which fails conversion.
    """
    import Live

    specs = []
    for note in notes:
        specs.append(
            Live.Clip.MidiNoteSpecification(
                pitch=int(note["pitch"]),
                start_time=float(note["start_time"]),
                duration=float(note["duration"]),
                velocity=float(note.get("velocity", NOTE_DEFAULTS["velocity"])),
                mute=bool(note.get("mute", NOTE_DEFAULTS["mute"])),
                probability=float(note.get("probability", NOTE_DEFAULTS["probability"])),
                velocity_deviation=float(
                    note.get("velocity_deviation", NOTE_DEFAULTS["velocity_deviation"])
                ),
                release_velocity=float(
                    note.get("release_velocity", NOTE_DEFAULTS["release_velocity"])
                ),
            )
        )
    return tuple(specs)


def _validate_note(note, *, require_id=False, require_all=False):
    if not isinstance(note, dict):
        raise bad_request("Each note must be an object", {"note": note})
    normalized = {}
    if require_id:
        if "note_id" not in note:
            raise bad_request("note_id is required", {"note": note})
        normalized["note_id"] = _as_int(note.get("note_id"), "note_id", minimum=0)
    for field in NOTE_REQUIRED_FIELDS:
        if require_all and field not in note:
            raise bad_request("%s is required" % field, {"note": note})
    for field, value in note.items():
        if field == "note_id":
            continue
        if field not in NOTE_FIELDS:
            raise bad_request("Unsupported MIDI note field", {"field": field})
        if field == "pitch":
            normalized[field] = _as_int(value, field, minimum=0, maximum=127)
        elif field == "start_time":
            normalized[field] = float(_as_float({field: value}, field, minimum=0.0))
        elif field == "duration":
            normalized[field] = float(_as_float({field: value}, field, minimum=0.000001))
        elif field == "velocity":
            normalized[field] = _as_int(value, field, minimum=0, maximum=127)
        elif field == "mute":
            if not isinstance(value, bool):
                raise bad_request("mute must be a boolean", {"field": field, "value": value})
            normalized[field] = value
        elif field == "probability":
            normalized[field] = float(_as_float({field: value}, field, minimum=0.0, maximum=1.0))
        elif field == "velocity_deviation":
            normalized[field] = _as_int(value, field, minimum=-127, maximum=127)
        elif field == "release_velocity":
            normalized[field] = _as_int(value, field, minimum=0, maximum=127)
    if require_all:
        for field, value in NOTE_DEFAULTS.items():
            normalized.setdefault(field, value)
    if len(normalized) == (1 if require_id else 0):
        raise bad_request("At least one editable note field is required", {"note": note})
    return normalized


def _validate_notes(notes, *, require_id=False, require_all=False, allow_empty=False):
    if not isinstance(notes, list):
        raise bad_request("notes must be a list", {"notes": notes})
    if not notes and not allow_empty:
        raise bad_request("notes must not be empty")
    return [
        _validate_note(note, require_id=require_id, require_all=require_all)
        for note in notes
    ]


def _validate_note_ids(note_ids):
    if not isinstance(note_ids, list) or not note_ids:
        raise bad_request("note_ids must be a non-empty list", {"note_ids": note_ids})
    return [_as_int(note_id, "note_id", minimum=0) for note_id in note_ids]


def _validate_range(note_range):
    if not isinstance(note_range, dict):
        raise bad_request("range must be an object", {"range": note_range})
    from_pitch = _as_int(note_range.get("from_pitch", 0), "from_pitch", minimum=0, maximum=127)
    pitch_span = _as_int(note_range.get("pitch_span", 128 - from_pitch), "pitch_span", minimum=1)
    if from_pitch + pitch_span > 128:
        raise bad_request(
            "pitch range exceeds MIDI note bounds",
            {"from_pitch": from_pitch, "pitch_span": pitch_span},
        )
    from_time = _as_float(note_range, "from_time", minimum=0.0)
    time_span = _as_float(note_range, "time_span", minimum=0.000001)
    return {
        "from_pitch": from_pitch,
        "pitch_span": pitch_span,
        "from_time": from_time,
        "time_span": time_span,
    }


def _require_midi_clip(clip, clip_ref):
    if not safe_get(clip, "is_midi_clip"):
        raise unsupported_operation(
            "Clip is not a MIDI clip; note mutation APIs are unavailable",
            {"clip_ref": clip_ref, "clip_type": _clip_type(clip)},
        )


def _all_notes(clip, clip_ref):
    if not hasattr(clip, "get_all_notes_extended"):
        raise unsupported_operation(
            "This Live version does not expose get_all_notes_extended",
            {"clip_ref": clip_ref},
        )
    return normalize_note_payload(clip.get_all_notes_extended())


def _notes_by_id(clip, clip_ref):
    return {note.get("note_id"): note for note in _all_notes(clip, clip_ref)}


def _notes_in_range(notes, note_range):
    pitch_end = note_range["from_pitch"] + note_range["pitch_span"]
    time_end = note_range["from_time"] + note_range["time_span"]
    return [
        note for note in notes
        if (
            note_range["from_pitch"] <= note.get("pitch", -1) < pitch_end
            and note_range["from_time"] <= note.get("start_time", -1.0) < time_end
        )
    ]


def _has_note_range(params):
    return any(params.get(name) is not None for name in ("from_time", "time_span", "from_pitch", "pitch_span"))


def _note_range(clip, params):
    from_pitch = params.get("from_pitch")
    pitch_span = params.get("pitch_span")
    from_time = params.get("from_time")
    time_span = params.get("time_span")
    if from_pitch is None:
        from_pitch = 0
    if pitch_span is None:
        pitch_span = 128 - int(from_pitch)
    if from_time is None:
        from_time = 0.0
    if time_span is None:
        time_span = safe_get(clip, "length", 0.0) or 0.0
    return {
        "from_pitch": int(from_pitch),
        "pitch_span": int(pitch_span),
        "from_time": float(from_time),
        "time_span": float(time_span),
    }


def get_clip(song, params, app=None):
    clip_ref = params["clip_ref"]
    clip, clip_ref, _track, _track_ref, _clip_index = resolve_arrangement_clip(song, clip_ref)
    return {"clip": serialize_clip(clip, clip_ref)}


def get_clip_notes(song, params, app=None):
    clip_ref = params["clip_ref"]
    clip, clip_ref, _track, _track_ref, _clip_index = resolve_arrangement_clip(song, clip_ref)
    if not safe_get(clip, "is_midi_clip"):
        raise unsupported_operation(
            "Clip is not a MIDI clip; note APIs are unavailable",
            {"clip_ref": clip_ref, "clip_type": _clip_type(clip)},
        )
    note_range = None
    if _has_note_range(params):
        if not hasattr(clip, "get_notes_extended"):
            raise unsupported_operation(
                "This Live version does not expose get_notes_extended",
                {"clip_ref": clip_ref},
            )
        note_range = _note_range(clip, params)
        payload = clip.get_notes_extended(
            note_range["from_pitch"],
            note_range["pitch_span"],
            note_range["from_time"],
            note_range["time_span"],
        )
    elif hasattr(clip, "get_all_notes_extended"):
        payload = clip.get_all_notes_extended()
    else:
        raise unsupported_operation(
            "This Live version does not expose get_all_notes_extended",
            {"clip_ref": clip_ref},
        )
    notes = normalize_note_payload(payload)
    return {
        "clip_ref": clip_ref,
        "clip": serialize_clip(clip, clip_ref),
        "range": note_range,
        "notes": notes,
        "note_count": len(notes),
    }


def _note_field_visibility(notes):
    fields = ("velocity", "mute", "probability", "velocity_deviation", "release_velocity")
    return {field: any(field in note for note in notes) for field in fields}


def inspect_clip_notes(song, params, app=None):
    result = get_clip_notes(song, params, app=app)
    notes = result["notes"]
    field_visibility = _note_field_visibility(notes)
    result["field_visibility"] = field_visibility
    result["missing_fields"] = [
        field for field, visible in field_visibility.items() if not visible
    ]
    result["limitations"] = []
    if result["missing_fields"]:
        result["limitations"].append(
            {
                "code": "MIDI_NOTE_FIELDS_NOT_OBSERVED",
                "message": "Some extended MIDI note fields were not present in the returned notes.",
                "details": {"fields": result["missing_fields"]},
            }
        )
    return result


def create_midi_clip(song, params, app=None):
    track_ref = params["track_ref"]
    start_time = _as_float(params, "start_time", minimum=0.0, maximum=ARRANGEMENT_TIME_LIMIT)
    length = _as_float(params, "length", minimum=0.000001)
    if start_time + length > ARRANGEMENT_TIME_LIMIT:
        raise bad_request(
            "MIDI clip end time exceeds the Arrangement time limit",
            {"start_time": start_time, "length": length},
        )
    dry_run = _dry_run(params)
    name = params.get("name")
    if name is not None and not isinstance(name, str):
        raise bad_request("name must be a string", {"name": name})
    track, track_ref, _track_index, kind = resolve_track(song, track_ref)
    if kind in ("return", "master") or not safe_get(track, "has_midi_input"):
        raise unsupported_operation(
            "Arrangement MIDI clips can only be created on MIDI tracks",
            {"track_ref": track_ref, "track_kind": kind},
        )
    if safe_get(track, "is_frozen"):
        raise unsupported_operation("Cannot create MIDI clips on frozen tracks", {"track_ref": track_ref})
    before_count = len(list(safe_get(track, "arrangement_clips", []) or []))
    changes = [
        {
            "kind": "clip_create",
            "before": None,
            "after": {
                "track_ref": track_ref,
                "start_time": start_time,
                "length": length,
                "name": name,
            },
        }
    ]
    result = _preview("create_midi_clip", track_ref, dry_run, changes)
    if dry_run:
        return result
    if not hasattr(track, "create_midi_clip"):
        raise unsupported_operation("Track does not expose create_midi_clip", {"track_ref": track_ref})
    track.create_midi_clip(start_time, length)
    clips = list(safe_get(track, "arrangement_clips", []) or [])
    if len(clips) <= before_count:
        raise object_not_found("Created MIDI clip was not visible in arrangement_clips", {"track_ref": track_ref})
    clip_index = before_count
    clip = clips[clip_index]
    if name is not None:
        clip.name = name
    clip_ref = "%s/arrangement_clip:%d" % (track_ref, clip_index)
    result["clip"] = serialize_clip(clip, clip_ref)
    return result


def add_clip_notes(song, params, app=None):
    clip_ref = params["clip_ref"]
    notes = _validate_notes(params.get("notes"), require_all=True)
    dry_run = _dry_run(params)
    clip, clip_ref, _track, _track_ref, _clip_index = resolve_arrangement_clip(song, clip_ref)
    _require_midi_clip(clip, clip_ref)
    changes = [
        {"kind": "note_add", "before": None, "after": note}
        for note in notes
    ]
    result = _preview("add_midi_notes", clip_ref, dry_run, changes)
    if dry_run:
        return result
    if not hasattr(clip, "add_new_notes"):
        raise unsupported_operation("Clip does not expose add_new_notes", {"clip_ref": clip_ref})
    result["added_note_ids"] = list(clip.add_new_notes(_note_specifications(notes)) or [])
    return result


def update_clip_notes(song, params, app=None):
    clip_ref = params["clip_ref"]
    patches = _validate_notes(params.get("notes"), require_id=True)
    dry_run = _dry_run(params)
    clip, clip_ref, _track, _track_ref, _clip_index = resolve_arrangement_clip(song, clip_ref)
    _require_midi_clip(clip, clip_ref)
    before_by_id = _notes_by_id(clip, clip_ref)
    updated_notes = []
    changes = []
    for patch in patches:
        note_id = patch["note_id"]
        before = before_by_id.get(note_id)
        if before is None:
            raise object_not_found("Referenced note does not exist", {"clip_ref": clip_ref, "note_id": note_id})
        after = dict(before)
        after.update(patch)
        updated_notes.append(after)
        changes.append({"kind": "note_update", "note_id": note_id, "before": before, "after": after})
    result = _preview("update_midi_notes", clip_ref, dry_run, changes)
    if dry_run:
        return result
    if not hasattr(clip, "apply_note_modifications"):
        raise unsupported_operation("Clip does not expose apply_note_modifications", {"clip_ref": clip_ref})
    if not hasattr(clip, "get_all_notes_extended"):
        raise unsupported_operation(
            "This Live version does not expose get_all_notes_extended",
            {"clip_ref": clip_ref},
        )
    vector = clip.get_all_notes_extended()
    live_notes_by_id = {}
    for live_note in vector:
        live_notes_by_id[getattr(live_note, "note_id", None)] = live_note
    for patch in patches:
        live_note = live_notes_by_id.get(patch["note_id"])
        if live_note is None:
            raise object_not_found(
                "Referenced note does not exist",
                {"clip_ref": clip_ref, "note_id": patch["note_id"]},
            )
        for field, value in patch.items():
            if field == "note_id":
                continue
            setattr(live_note, field, value)
    clip.apply_note_modifications(vector)
    return result


def delete_clip_notes(song, params, app=None):
    clip_ref = params["clip_ref"]
    note_ids = _validate_note_ids(params.get("note_ids"))
    dry_run = _dry_run(params)
    clip, clip_ref, _track, _track_ref, _clip_index = resolve_arrangement_clip(song, clip_ref)
    _require_midi_clip(clip, clip_ref)
    before_by_id = _notes_by_id(clip, clip_ref)
    changes = []
    for note_id in note_ids:
        before = before_by_id.get(note_id)
        if before is None:
            raise object_not_found("Referenced note does not exist", {"clip_ref": clip_ref, "note_id": note_id})
        changes.append({"kind": "note_delete", "note_id": note_id, "before": before, "after": None})
    result = _preview("delete_midi_notes", clip_ref, dry_run, changes)
    if dry_run:
        return result
    if not hasattr(clip, "remove_notes_by_id"):
        raise unsupported_operation("Clip does not expose remove_notes_by_id", {"clip_ref": clip_ref})
    clip.remove_notes_by_id(tuple(note_ids))
    return result


def replace_clip_notes(song, params, app=None):
    clip_ref = params["clip_ref"]
    note_range = _validate_range(params.get("range"))
    notes = _validate_notes(params.get("notes"), require_all=True, allow_empty=True)
    dry_run = _dry_run(params)
    clip, clip_ref, _track, _track_ref, _clip_index = resolve_arrangement_clip(song, clip_ref)
    _require_midi_clip(clip, clip_ref)
    deleted_notes = _notes_in_range(_all_notes(clip, clip_ref), note_range)
    changes = [
        {
            "kind": "note_delete",
            "note_id": note.get("note_id"),
            "before": note,
            "after": None,
        }
        for note in deleted_notes
    ]
    changes.extend({"kind": "note_add", "before": None, "after": note} for note in notes)
    result = _preview("replace_midi_notes", clip_ref, dry_run, changes)
    result["range"] = note_range
    if dry_run:
        return result
    if not hasattr(clip, "remove_notes_extended"):
        raise unsupported_operation("Clip does not expose remove_notes_extended", {"clip_ref": clip_ref})
    if notes and not hasattr(clip, "add_new_notes"):
        raise unsupported_operation("Clip does not expose add_new_notes", {"clip_ref": clip_ref})
    replacements = _note_specifications(notes)
    originals = _note_specifications(deleted_notes)

    clip.remove_notes_extended(
        note_range["from_pitch"],
        note_range["pitch_span"],
        note_range["from_time"],
        note_range["time_span"],
    )
    try:
        added_note_ids = clip.add_new_notes(replacements) if notes else []
    except Exception:
        clip.add_new_notes(originals)
        raise
    result["added_note_ids"] = list(added_note_ids or [])
    return result


def inspect_clip_automation(song, params, app=None):
    clip_ref = params["clip_ref"]
    clip, clip_ref, _track, _track_ref, _clip_index = resolve_arrangement_clip(song, clip_ref)
    view = safe_get(clip, "view")
    return {
        "clip_ref": clip_ref,
        "clip": serialize_clip(clip, clip_ref),
        "has_envelopes": safe_get(clip, "has_envelopes"),
        "clip_view_available": view is not None,
        "mutable": False,
        "limitations": [
            {
                "code": "AUTOMATION_MUTATION_UNSUPPORTED",
                "message": "Automation/envelope mutation is intentionally unsupported in this pass.",
            },
            {
                "code": "AUTOMATION_ENUMERATION_UNAVAILABLE",
                "message": "The local LOM docs expose has_envelopes but not a safe envelope enumeration API.",
            },
        ],
    }


def move_arrangement_clip(song, params, app=None):
    clip_ref = params["clip_ref"]
    _as_float(params, "start_time", minimum=0.0, maximum=ARRANGEMENT_TIME_LIMIT)
    _dry_run(params)
    raise unsupported_operation(
        "Moving Arrangement clips is not exposed as a clean LOM operation in this bridge.",
        {
            "clip_ref": clip_ref,
            "limitation": "Clip.start_time is read-only and no Arrangement clip move function is documented.",
        },
    )


def get_audio_clip_warp_markers(song, params, app=None):
    clip_ref = params["clip_ref"]
    clip, clip_ref, _track, _track_ref, _clip_index = resolve_arrangement_clip(song, clip_ref)
    if not safe_get(clip, "is_audio_clip"):
        raise unsupported_operation(
            "Warp markers are only available for audio clips.",
            {"clip_ref": clip_ref, "clip_type": _clip_type(clip)},
        )
    raw_markers = safe_get(clip, "warp_markers")
    if raw_markers is None:
        raise unsupported_operation(
            "This Live version did not expose warp markers for the audio clip.",
            {"clip_ref": clip_ref, "clip_type": _clip_type(clip)},
        )
    markers = normalize_warp_markers(raw_markers)
    return {
        "clip_ref": clip_ref,
        "clip": serialize_clip(clip, clip_ref),
        "markers": markers,
        "marker_count": len(markers),
        "raw_marker_type": type(raw_markers).__name__,
    }
