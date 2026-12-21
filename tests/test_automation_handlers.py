import pytest
from remote_scripts.AbletonLiveBridge.commands.automation import (
    create_session_audio_clip,
    delete_clip,
    duplicate_clip_to_arrangement,
    write_session_clip_envelope,
)
from remote_scripts.AbletonLiveBridge.commands.registry import CommandRegistry
from remote_scripts.AbletonLiveBridge.errors import BridgeCommandError

from tests.fake_live.fake_objects import FakeDevice, FakeParameter, FakeSong

AUDIO_SLOT = "track:1/clip_slot:0"
AUDIO_CLIP = "track:1/arrangement_clip:0"
PARKED_CLIP = "track:1/arrangement_clip:1"
CARRIER = "C:/Scratch/silence.wav"
RIDE = [
    {"time": 0.0, "value": 0.85},
    {"time": 2.0, "value": 0.6},
    {"time": 4.0, "value": 0.85},
]


def carrier_with_ride(song):
    create_session_audio_clip(
        song, {"slot_ref": AUDIO_SLOT, "file_path": CARRIER, "dry_run": False}
    )
    return write_session_clip_envelope(
        song, {"slot_ref": AUDIO_SLOT, "points": RIDE, "dry_run": False}
    )


def duplicate(song, source_ref, destination_time):
    return duplicate_clip_to_arrangement(
        song,
        {
            "source_ref": source_ref,
            "destination_time": destination_time,
            "dry_run": False,
        },
    )


def test_create_session_audio_clip_previews_then_creates_a_warped_clip():
    song = FakeSong()
    slot = song.tracks[1].clip_slots[0]
    request = {"slot_ref": AUDIO_SLOT, "file_path": CARRIER}

    preview = create_session_audio_clip(song, request)
    assert preview["dry_run"] is True
    assert slot.has_clip is False

    created = create_session_audio_clip(song, dict(request, dry_run=False))
    assert created["clip"]["warping"] is True
    assert slot.clip.file_path == CARRIER


def test_create_session_audio_clip_rejects_a_midi_track():
    request = {"slot_ref": "track:0/clip_slot:0", "file_path": CARRIER}

    with pytest.raises(BridgeCommandError) as refused:
        create_session_audio_clip(FakeSong(), request)

    assert refused.value.code == "UNSUPPORTED_LOM_OPERATION"


def test_write_envelope_reads_back_each_point():
    song = FakeSong()

    written = carrier_with_ride(song)

    assert written["changes"][0]["parameter"] == "track:1/mixer:volume"
    assert [sample["value"] for sample in written["samples"]] == [
        0.85,
        0.6,
        0.85,
    ]
    assert song.tracks[1].clip_slots[0].clip.has_envelopes is True


def test_write_envelope_rejects_a_value_outside_the_parameter_range():
    song = FakeSong()
    create_session_audio_clip(
        song, {"slot_ref": AUDIO_SLOT, "file_path": CARRIER, "dry_run": False}
    )
    too_loud = [{"time": 0.0, "value": 1.5}]

    with pytest.raises(BridgeCommandError) as refused:
        write_session_clip_envelope(
            song, {"slot_ref": AUDIO_SLOT, "points": too_loud}
        )

    assert refused.value.code == "BAD_REQUEST"


def test_write_envelope_targets_a_device_parameter_on_the_same_track():
    song = FakeSong()
    track = song.tracks[1]
    frequency = FakeParameter("Band 1 Frequency", 0.5)
    track.devices.append(FakeDevice("Pro-Q 4", [frequency]))
    frequency_ref = "track:1/device:0/parameter:0"
    create_session_audio_clip(
        song, {"slot_ref": AUDIO_SLOT, "file_path": CARRIER, "dry_run": False}
    )

    written = write_session_clip_envelope(
        song,
        {
            "slot_ref": AUDIO_SLOT,
            "parameter_ref": frequency_ref,
            "points": [{"time": 0.0, "value": 0.25}],
            "dry_run": False,
        },
    )
    duplicate(song, AUDIO_SLOT, 32.0)

    assert written["changes"][0]["parameter"] == frequency_ref
    assert frequency.automation_state == 1
    assert track.mixer_device.volume.automation_state == 0


def test_write_envelope_refuses_a_parameter_on_another_track():
    song = FakeSong()
    create_session_audio_clip(
        song, {"slot_ref": AUDIO_SLOT, "file_path": CARRIER, "dry_run": False}
    )
    other_track_parameter = "track:0/device:0/parameter:0"

    with pytest.raises(BridgeCommandError) as refused:
        write_session_clip_envelope(
            song,
            {
                "slot_ref": AUDIO_SLOT,
                "parameter_ref": other_track_parameter,
                "points": [{"time": 0.0, "value": 0.5}],
            },
        )

    assert refused.value.code == "BAD_REQUEST"


def test_only_a_session_clip_writes_the_automation_lane():
    song = FakeSong()
    carrier_with_ride(song)

    from_arrangement = duplicate(song, AUDIO_CLIP, 16.0)
    assert from_arrangement["track"]["volume_automation_state"] == 0

    from_session = duplicate(song, AUDIO_SLOT, 32.0)
    assert from_session["track"]["volume_automation_state"] == 1


def test_park_stamp_put_back_keeps_the_clip_and_the_automation():
    song = FakeSong()
    track = song.tracks[1]
    carrier_with_ride(song)

    duplicate(song, AUDIO_CLIP, 16.0)
    stamped = duplicate(song, AUDIO_SLOT, 0.0)
    put_back = duplicate(song, PARKED_CLIP, 0.0)
    delete_clip(song, {"clip_ref": PARKED_CLIP, "dry_run": False})
    delete_clip(song, {"clip_ref": AUDIO_SLOT, "dry_run": False})

    assert stamped["track"]["arrangement_clips"][0]["name"] == "Session Audio"
    assert put_back["track"]["arrangement_clips"][0]["name"] == "Audio Loop"
    assert [clip.name for clip in track.arrangement_clips] == ["Audio Loop"]
    assert track.mixer_device.volume.automation_state == 1
    assert track.clip_slots[0].has_clip is False


def test_registry_routes_the_automation_commands():
    registry = CommandRegistry(song_getter=FakeSong)
    request = {
        "id": "1",
        "type": "clip.delete",
        "params": {"clip_ref": AUDIO_CLIP},
    }

    response = registry.handle(request)

    assert response["ok"] is True
    assert response["result"]["operation"] == "delete_clip"
