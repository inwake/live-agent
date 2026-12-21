from __future__ import annotations

import argparse

from ableton_live_client import LiveBridgeClient

PARK_GAP_BEATS = 16.0
LOM_COLLECTIONS = {
    "track": "tracks",
    "device": "devices",
    "chain": "chains",
    "parameter": "parameters",
}


def lom_path(parameter_ref):
    steps = [segment.split(":") for segment in parameter_ref.split("/")]
    walked = [f"{LOM_COLLECTIONS[kind]} {index}" for kind, index in steps]
    return "live_set " + " ".join(walked)


def ref_of_clip_starting_at(track_state, start_time):
    starting_there = [
        clip["ref"]
        for clip in track_state["arrangement_clips"]
        if abs(clip["start_time"] - start_time) < 1e-6
    ]
    return starting_there[0]


def refs_of_clips_named(track_state, name):
    return [
        clip["ref"]
        for clip in track_state["arrangement_clips"]
        if clip["name"] == name
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("set_name")
    parser.add_argument("carrier_path")
    parser.add_argument("--track", type=int, default=0)
    parser.add_argument("--parameter-ref")
    arguments = parser.parse_args()

    client = LiveBridgeClient(timeout=30.0)
    track_ref = f"track:{arguments.track}"
    slot_ref = f"{track_ref}/clip_slot:0"
    target_ref = f"{track_ref}/arrangement_clip:0"
    mixer_volume = f"live_set tracks {arguments.track} mixer_device volume"
    targets_mixer_volume = arguments.parameter_ref is None
    parameter_path = (
        mixer_volume if targets_mixer_volume
        else lom_path(arguments.parameter_ref)
    )
    chosen_parameter = (
        {} if targets_mixer_volume
        else {"parameter_ref": arguments.parameter_ref}
    )

    open_set = client.call("lom.query", path="live_set", properties=["name"])
    open_name = open_set["properties"]["name"]["value"]
    if open_name != arguments.set_name:
        raise SystemExit(
            f"Open set is {open_name!r}, expected {arguments.set_name!r}"
        )

    def parameter_now():
        read = client.call(
            "lom.query",
            path=parameter_path,
            properties=["name", "value", "min", "max", "automation_state"],
        )
        return {
            name: detail["value"] for name, detail in read["properties"].items()
        }

    def show(label, track_state):
        print(f"=== {label}")
        automation_state = parameter_now()["automation_state"]
        print(f"parameter automation_state: {automation_state}")
        for clip in track_state["arrangement_clips"]:
            print(
                f"  {clip['ref']} | {clip['start_time']:g}"
                f" to {clip['end_time']:g}"
                f" | warped {clip['warping']} | {clip['name']}"
            )

    def duplicate(source_ref, destination_time):
        duplicated = client.call(
            "clip.duplicate_to_arrangement",
            source_ref=source_ref,
            destination_time=destination_time,
            dry_run=False,
        )
        return duplicated["track"]

    def delete(clip_ref):
        deleted = client.call("clip.delete", clip_ref=clip_ref, dry_run=False)
        return deleted["track"]

    preview = client.call(
        "clip.duplicate_to_arrangement",
        source_ref=target_ref,
        destination_time=0.0,
    )
    before = preview["changes"][0]["before"]
    parameter = parameter_now()
    print(f"=== parameter: {parameter}")
    show("before", before)
    target = before["arrangement_clips"][0]
    resting_value = parameter["value"]
    quarter_range = (parameter["max"] - parameter["min"]) / 4
    room_below = resting_value - quarter_range >= parameter["min"]
    moved_value = (
        resting_value - quarter_range if room_below
        else resting_value + quarter_range
    )
    length = target["length"]
    ride = [
        {"time": 0.0, "value": resting_value},
        {"time": length * 0.25, "value": resting_value},
        {"time": length * 0.5, "value": moved_value},
        {"time": length * 0.75, "value": moved_value},
        {"time": length, "value": resting_value},
    ]

    created = client.call(
        "clip.create_session_audio",
        slot_ref=slot_ref,
        file_path=arguments.carrier_path,
        dry_run=False,
    )
    carrier = created["clip"]
    print(f"=== carrier clip: {carrier}")
    written = client.call(
        "clip.write_session_envelope",
        slot_ref=slot_ref,
        points=ride,
        dry_run=False,
        **chosen_parameter,
    )
    print(f"=== envelope read back: {written['samples']}")

    last_end = max(clip["end_time"] for clip in before["arrangement_clips"])
    stamp_end = target["start_time"] + carrier["length"]
    park_time = max(last_end, stamp_end) + PARK_GAP_BEATS

    show("parked", duplicate(target_ref, park_time))
    stamped = duplicate(slot_ref, target["start_time"])
    show("stamped", stamped)
    parked_ref = ref_of_clip_starting_at(stamped, park_time)
    put_back = duplicate(parked_ref, target["start_time"])
    show("put back", put_back)

    remaining = delete(ref_of_clip_starting_at(put_back, park_time))
    carrier_leftovers = refs_of_clips_named(remaining, carrier["name"])
    while carrier_leftovers:
        remaining = delete(carrier_leftovers[0])
        carrier_leftovers = refs_of_clips_named(remaining, carrier["name"])
    show("after cleanup", delete(slot_ref))


if __name__ == "__main__":
    main()
