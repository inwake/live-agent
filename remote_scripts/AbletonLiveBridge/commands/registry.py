from __future__ import annotations

from ..errors import BridgeCommandError
from ..protocol import err, ok
from .song import scan_song
from .arrangement import get_arrangement_clips
from .automation import (
    create_session_audio_clip,
    delete_clip,
    duplicate_clip_to_arrangement,
    write_session_clip_envelope,
)
from .clips import (
    add_clip_notes,
    create_midi_clip,
    delete_clip_notes,
    get_audio_clip_warp_markers,
    get_clip,
    get_clip_notes,
    inspect_clip_automation,
    inspect_clip_notes,
    move_arrangement_clip,
    replace_clip_notes,
    update_clip_notes,
)
from .devices import (
    get_device_parameters,
    get_track_devices,
    inspect_device_tree,
    inspect_live_set_capabilities,
    inspect_parameter_exposure,
    inspect_track_detail,
)
from .lom import query_lom
from .selection import get_selected_context


class CommandRegistry:
    def __init__(self, song_getter, app_getter=None):
        self.song_getter = song_getter
        self.app_getter = app_getter or (lambda: None)
        self.handlers = {
            "song.scan": scan_song,
            "arrangement.get_clips": get_arrangement_clips,
            "clip.get": get_clip,
            "clip.get_notes": get_clip_notes,
            "clip.inspect_notes": inspect_clip_notes,
            "clip.get_warp_markers": get_audio_clip_warp_markers,
            "clip.create_midi": create_midi_clip,
            "clip.add_notes": add_clip_notes,
            "clip.update_notes": update_clip_notes,
            "clip.delete_notes": delete_clip_notes,
            "clip.replace_notes": replace_clip_notes,
            "clip.inspect_automation": inspect_clip_automation,
            "clip.move_arrangement": move_arrangement_clip,
            "clip.create_session_audio": create_session_audio_clip,
            "clip.write_session_envelope": write_session_clip_envelope,
            "clip.duplicate_to_arrangement": duplicate_clip_to_arrangement,
            "clip.delete": delete_clip,
            "track.get_devices": get_track_devices,
            "device.get_parameters": get_device_parameters,
            "track.inspect_detail": inspect_track_detail,
            "device.inspect_tree": inspect_device_tree,
            "set.inspect_parameter_exposure": inspect_parameter_exposure,
            "set.inspect_capabilities": inspect_live_set_capabilities,
            "selection.get_context": get_selected_context,
            "lom.query": query_lom,
        }

    def handle(self, request):
        request_id = request.get("id")
        command_type = request.get("type")
        handler = self.handlers.get(command_type)
        if not handler:
            return err(request_id, "UNKNOWN_COMMAND", "Unknown command", {"type": command_type})
        try:
            result = handler(self.song_getter(), request.get("params") or {}, app=self.app_getter())
            return ok(request_id, result)
        except BridgeCommandError as exc:
            return err(request_id, exc.code, exc.message, exc.details)
        except Exception as exc:
            return err(request_id, "LIVE_API_ERROR", str(exc), {"type": command_type})
