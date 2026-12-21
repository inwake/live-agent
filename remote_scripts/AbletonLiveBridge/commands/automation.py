from __future__ import annotations

from ..errors import bad_request, object_not_found, unsupported_operation
from ..serializers import safe_get
from .clips import ARRANGEMENT_TIME_LIMIT, _as_float, _dry_run, _preview
from .resolvers import (
    resolve_arrangement_clip,
    resolve_clip_slot,
    resolve_parameter,
)


def _clip_summary(clip):
    return {
        "name": safe_get(clip, "name"),
        "start_time": safe_get(clip, "start_time"),
        "end_time": safe_get(clip, "end_time"),
        "length": safe_get(clip, "length"),
        "is_audio_clip": bool(safe_get(clip, "is_audio_clip")),
        "warping": bool(safe_get(clip, "warping")),
        "has_envelopes": bool(safe_get(clip, "has_envelopes")),
    }


def _track_state(track, track_ref):
    clips = list(safe_get(track, "arrangement_clips", []) or [])
    summaries = [
        dict(
            _clip_summary(clip),
            ref="%s/arrangement_clip:%d" % (track_ref, index),
        )
        for index, clip in enumerate(clips)
    ]
    volume = track.mixer_device.volume
    return {
        "arrangement_clips": summaries,
        "volume_automation_state": int(volume.automation_state),
    }


def _resolve_clip(song, clip_ref):
    names_a_slot = isinstance(clip_ref, str) and "/clip_slot:" in clip_ref
    if not names_a_slot:
        clip, ref, track, track_ref, _index = resolve_arrangement_clip(
            song, clip_ref
        )
        return clip, ref, track, track_ref, None
    slot, ref, track, track_ref = resolve_clip_slot(song, clip_ref)
    if not safe_get(slot, "has_clip"):
        raise object_not_found("Clip slot is empty", {"clip_ref": ref})
    return slot.clip, ref, track, track_ref, slot


def _envelope_target(song, parameter_ref, track, track_ref):
    if parameter_ref is None:
        return track.mixer_device.volume, "%s/mixer:volume" % track_ref
    parameter, ref, _device, _device_ref, _owner, owner_ref, _, _ = (
        resolve_parameter(song, parameter_ref)
    )
    if owner_ref != track_ref:
        raise bad_request(
            "An envelope can only target a parameter on the clip's own track",
            {"parameter_ref": ref, "track_ref": track_ref},
        )
    return parameter, ref


def _envelope_points(raw_points, parameter):
    if not isinstance(raw_points, list) or not raw_points:
        raise bad_request(
            "points must be a non-empty list", {"points": raw_points}
        )
    points = []
    for raw_point in raw_points:
        if not isinstance(raw_point, dict):
            raise bad_request(
                "Each point needs a time and a value", {"point": raw_point}
            )
        time = _as_float(raw_point, "time", minimum=0.0)
        value = _as_float(
            raw_point, "value", minimum=parameter.min, maximum=parameter.max
        )
        points.append((time, value))
    times = [time for time, _value in points]
    if times != sorted(times):
        raise bad_request("Point times must not decrease", {"times": times})
    return points


def create_session_audio_clip(song, params, app=None):
    file_path = params.get("file_path")
    if not isinstance(file_path, str) or not file_path:
        raise bad_request(
            "file_path must be a string", {"file_path": file_path}
        )
    dry_run = _dry_run(params)
    slot, slot_ref, track, track_ref = resolve_clip_slot(
        song, params.get("slot_ref")
    )
    if not safe_get(track, "has_audio_input"):
        raise unsupported_operation(
            "Session audio clips need an audio track",
            {"track_ref": track_ref},
        )
    if safe_get(slot, "has_clip"):
        raise bad_request("Clip slot is not empty", {"slot_ref": slot_ref})
    created = {"slot_ref": slot_ref, "file_path": file_path, "warping": True}
    changes = [
        {"kind": "session_clip_create", "before": None, "after": created}
    ]
    result = _preview("create_session_audio_clip", slot_ref, dry_run, changes)
    if dry_run:
        return result

    slot.create_audio_clip(file_path)
    slot.clip.warping = True
    result["clip"] = _clip_summary(slot.clip)
    return result


def write_session_clip_envelope(song, params, app=None):
    dry_run = _dry_run(params)
    slot, slot_ref, track, track_ref = resolve_clip_slot(
        song, params.get("slot_ref")
    )
    if not safe_get(slot, "has_clip"):
        raise object_not_found("Clip slot is empty", {"slot_ref": slot_ref})
    clip = slot.clip
    parameter, parameter_ref = _envelope_target(
        song, params.get("parameter_ref"), track, track_ref
    )
    points = _envelope_points(params.get("points"), parameter)
    changes = [
        {
            "kind": "envelope_write",
            "parameter": parameter_ref,
            "before": {"has_envelopes": bool(safe_get(clip, "has_envelopes"))},
            "after": [{"time": time, "value": value} for time, value in points],
        }
    ]
    result = _preview(
        "write_session_clip_envelope", slot_ref, dry_run, changes
    )
    if dry_run:
        return result

    import Live

    if clip.automation_envelope(parameter) is not None:
        clip.clear_envelope(parameter)
    envelope = clip.create_automation_envelope(parameter)
    for time, value in reversed(points):
        envelope.create_event(Live.Envelope.EnvelopeEvent(time, value))
    result["samples"] = [
        {"time": time, "value": envelope.value_at_time(time)}
        for time, _value in points
    ]
    return result


def duplicate_clip_to_arrangement(song, params, app=None):
    destination_time = _as_float(
        params,
        "destination_time",
        minimum=0.0,
        maximum=ARRANGEMENT_TIME_LIMIT,
    )
    dry_run = _dry_run(params)
    clip, clip_ref, track, track_ref, _slot = _resolve_clip(
        song, params.get("source_ref")
    )
    placed = {
        "source_ref": clip_ref,
        "destination_time": destination_time,
        "length": safe_get(clip, "length"),
    }
    changes = [
        {
            "kind": "clip_duplicate_to_arrangement",
            "before": _track_state(track, track_ref),
            "after": placed,
        }
    ]
    result = _preview(
        "duplicate_clip_to_arrangement", clip_ref, dry_run, changes
    )
    if dry_run:
        return result

    track.duplicate_clip_to_arrangement(clip, destination_time)
    result["track"] = _track_state(track, track_ref)
    return result


def delete_clip(song, params, app=None):
    dry_run = _dry_run(params)
    clip, clip_ref, track, track_ref, slot = _resolve_clip(
        song, params.get("clip_ref")
    )
    changes = [
        {"kind": "clip_delete", "before": _clip_summary(clip), "after": None}
    ]
    result = _preview("delete_clip", clip_ref, dry_run, changes)
    if dry_run:
        return result

    if slot is None:
        track.delete_clip(clip)
    else:
        slot.delete_clip()
    result["track"] = _track_state(track, track_ref)
    return result
