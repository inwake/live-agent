from __future__ import annotations

from ableton_live_client.orm import LiveSet


class RecordingClient:
    def __init__(self):
        self.calls = []

    def call(self, command_type, **params):
        self.calls.append((command_type, params))
        return {"command_type": command_type, "params": params}


def test_live_set_facade_exposes_v01_read_commands():
    client = RecordingClient()
    live_set = LiveSet(client)

    assert live_set.scan()["command_type"] == "song.scan"
    assert live_set.arrangement_clips("track:0")["params"] == {"track_ref": "track:0"}
    assert live_set.clip("track:0/arrangement_clip:0")["command_type"] == "clip.get"
    assert live_set.clip_notes("track:0/arrangement_clip:0")["command_type"] == "clip.get_notes"
    assert (
        live_set.audio_clip_warp_markers("track:1/arrangement_clip:0")["command_type"]
        == "clip.get_warp_markers"
    )
    assert live_set.devices("track:0")["command_type"] == "track.get_devices"
    assert live_set.device_parameters("track:0/device:0")["command_type"] == "device.get_parameters"
    assert live_set.selected_context()["command_type"] == "selection.get_context"
    assert live_set.inspect_capabilities()["command_type"] == "set.inspect_capabilities"
    assert live_set.inspect_track_detail("return_track:0")["params"] == {"track_ref": "return_track:0"}
    assert live_set.inspect_device_tree("track:0/device:0")["command_type"] == "device.inspect_tree"
    assert live_set.inspect_clip_notes("track:0/arrangement_clip:0")["command_type"] == "clip.inspect_notes"
    assert live_set.inspect_parameter_exposure()["command_type"] == "set.inspect_parameter_exposure"
    assert live_set.create_midi_clip("track:0", 8.0, 4.0)["command_type"] == "clip.create_midi"
    assert live_set.add_midi_notes("track:0/arrangement_clip:0", [])["command_type"] == "clip.add_notes"
    assert live_set.update_midi_notes("track:0/arrangement_clip:0", [])["command_type"] == "clip.update_notes"
    assert live_set.delete_midi_notes("track:0/arrangement_clip:0", [1])["command_type"] == "clip.delete_notes"
    assert live_set.replace_midi_notes("track:0/arrangement_clip:0", [], {})["command_type"] == "clip.replace_notes"
    assert live_set.inspect_clip_automation("track:0/arrangement_clip:0")["command_type"] == "clip.inspect_automation"
    assert live_set.move_arrangement_clip("track:0/arrangement_clip:0", 16.0)["command_type"] == "clip.move_arrangement"
