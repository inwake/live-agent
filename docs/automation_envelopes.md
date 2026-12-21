# Automation envelopes

What Live lets a Remote Script read and write about automation, what this bridge does with it today, and what is still unproven. The use case that raised it: levelling a long recording section by section with slow gain rides ahead of a processing chain, calculated from measurements instead of drawn by hand.

Checked on 2026-12-20 against Ableton Live 12 Suite 12.4.17 on Windows. Every statement below says how it was established.

## Short answer

Clip envelopes are reachable from Python. Arrangement is not: Live's own description of `automation_envelope` says it returns `None` for Arrangement clips, and no member was found for Arrangement track automation. Two routes around that work. Writing breakpoints into a copy of the set file: Live opened an edited copy and drew the automation. And, inside the running set, stamping the lane from a temporary Session clip while the real clip is parked out of the way: confirmed on a scratch set.

## Where the bridge stands

- `inspect_clip_automation` (`remote_scripts/AbletonLiveBridge/commands/clips.py`) returns `has_envelopes` and two limitations: `AUTOMATION_MUTATION_UNSUPPORTED` and `AUTOMATION_ENUMERATION_UNAVAILABLE`.
- The second limitation says the local LOM docs expose `has_envelopes` but no safe enumeration API. That is true of the vendored index in `docs/vendor/cycling74_lom_live_current`, which lists only `has_envelopes`, `clear_envelope` and `clear_all_envelopes` on Clip, plus `show_envelope`, `hide_envelope` and `select_envelope_parameter` on the clip view.
- `query_lom` walks the object model by attribute access and integer index and never calls a method.
- Four experimental commands in `commands/automation.py` serve the Session route below: `clip.create_session_audio`, `clip.write_session_envelope`, `clip.duplicate_to_arrangement` and `clip.delete`. Each defaults to a dry run. They are not exposed as MCP tools.

## Confirmed in the running Live

Read through `query_lom` on two Arrangement audio clips, one track and one mixer parameter. No method was called. A second, independent query through the same bridge returned the same values.

- `Clip.automation_envelopes` is a list attribute. It was empty on both clips, and both had `has_envelopes` false.
- `Clip.automation_envelope` is callable.
- `Clip.create_automation_envelope`, `Clip.clear_envelope` and `Clip.clear_all_envelopes` are callable.
- `Track` has no `automation_envelopes`, `automation_envelope` or `create_automation_envelope`.
- `DeviceParameter.automation_state` is readable.
- `Track.duplicate_clip_to_arrangement`, `Track.create_audio_clip` and `Track.delete_clip` are callable.
- `ClipSlot.create_audio_clip`, `ClipSlot.create_clip` and `ClipSlot.delete_clip` are callable.
- `Song.begin_undo_step`, `Song.end_undo_step` and `Song.undo` are callable.

So the Python runtime exposes Clip members that the Max LOM index does not list.

## Stated by Live's own built-in descriptions

The Live executable carries the description text of its Python API. These lines were read out of the 12.4.17 executable and are quoted as found. The executable stores them as loose text, so each is matched to a member by its wording.

- `automation_envelope`: "Return the envelope for the given parameter. Returns None if the envelope doesn't exist. Returns None for Arrangement clips. Returns None for parameters from a different track."
- `create_automation_envelope`: "Creates an envelope for a given parameter and returns it. This should only be used if the envelope doesn't exist. Raises an error if the envelope can't be created."
- `automation_envelopes`: "Const access to a list of all automation envelopes for this clip."
- The envelope class: "This class represents an automation or modulation envelope in Live." It has "Read-only access to the parameter controlled by the envelope."
- `insert_step`: "Given a start time, a step length and a value, creates a step in the envelope."
- Envelope events: "This is a class that represents an envelope event.", "Create a new envelope event with custom control coefficients." and "This class represents the control coefficients of an envelope event."

These names are present in the executable with no description found beside them: `events_in_range`, `create_event`, `delete_events_in_range`, `value_at_time`.

## Still unverified

- What `events_in_range` and `delete_events_in_range` take and return. An outside source reports them as reading and deleting breakpoints. The other two are confirmed by use on 12.4.17: `envelope.create_event(Live.Envelope.EnvelopeEvent(time, value))` writes a point, with time in beats from the clip start and the value in the parameter's own range, and `envelope.value_at_time(time)` reads the curve.
- Whether `create_automation_envelope` raises on an Arrangement clip. Its description allows for failure and does not say when.
- Whether Arrangement track automation is reachable through some other member. None was found; that is not proof there is none.

## What this changes

- **Enumeration.** On this Live version an envelope list is one attribute read away, so `AUTOMATION_ENUMERATION_UNAVAILABLE` no longer describes the runtime. `inspect_clip_automation` can report how many envelopes a clip has, and `query_lom` already reads `automation_envelopes`. Navigating into an entry is untested, because both lists were empty.
- **Breakpoints.** Reading them means calling methods. `query_lom` stays method-free by design, so this needs its own read command.
- **Arrangement.** Per Live's own description, the clip envelope route does not serve Arrangement clips. This is the part an Arrangement-first bridge needs, and Python does not provide it.

## Routes to Arrangement automation

1. **Inside Live.** Write an envelope on a Session clip and move it into Arrangement. Live is reported to turn Session automation into track automation when clips are recorded into Arrangement; neither that nor a scripted transfer was checked here.
2. **In the set file.** A Live set is gzipped XML, and track automation in it is a list of time and value pairs. Writing them into a copy needs no playback and no rendering, so hours of automation cost the same as seconds. It works outside the Remote Script, the set has to be reopened, and the user's original file must never be the one written.

### Session route: what it needs and what stands in the way

The proposal is one tool call that hides six operations: create a temporary Session clip, create its envelope, insert breakpoints, duplicate the clip into Arrangement, verify, remove the temporary clip. It keeps the live connection, needs no reload and could be undone inside Live.

The members it relies on are callable in the running Live (see above), and the executable describes `duplicate_clip_to_arrangement` as "Duplicate the given clip into the arrangement of this track at the provided" destination time. They were first called in the run recorded below.

What must still be true after the call returns: every existing Arrangement clip is where it was, with the same audio, warp state and gain, and any automation the user drew is intact.

- **The carrier lands on the audio.** Per Live's own description an envelope cannot target a parameter on a different track, so the carrier clip has to be duplicated onto the track that owns the parameter. An Arrangement track holds one clip per position. On a track that carries one long recording, the carrier overwrites that stretch of it. For that layout this is the whole problem, not a detail.
- **An audio track needs an audio carrier.** The temporary clip has to be an audio clip, so it needs some file to point at.
- **A way round, reported.** See "Park, stamp, put back" below, which keeps everything on one track. A cruder alternative, unverified: a second audio track that takes its input from the first, set to monitor its input, can hold a gain device and receive the carrier clips. Nothing overwrites the recording. It costs an extra track and routing in every set.
- **Cleanup.** Whether the track automation stays once the carrier clip is removed from Arrangement is untested, and Live's Lock Envelopes option may decide it.
- **Failure halfway.** The duplicate is the only step that changes Arrangement. If anything after it fails and the steps are not one undo, a carrier clip is left on the timeline. Whether the two undo-step calls group all six operations is untested.

### Park, stamp, put back: reported by Producer Pal, confirmed here on a scratch set

Producer Pal, another open-source Live bridge, documents a way past the first obstacle in `dev/live-api/arrangement-automation.md` of `adamjmurray/producer-pal`, measured on Live 12.4.6 with one point checked on 12.4.16. Their findings, as they report them:

- `Track.duplicate_clip_to_arrangement(session_clip, time)` writes each of the Session clip's automation envelopes into the track's lane and replaces the Arrangement clips under the span.
- Copying an Arrangement clip writes nothing to the lane and clears nothing.
- Deleting the copied clip afterwards leaves the lane as written.
- The temporary clip must be warped on an audio track, or its envelope writes nothing. The Arrangement clip's own warping does not matter, so a recording can stay unwarped.
- With Options > Lock Envelopes on, the copy places the clip and writes nothing, with no error. The setting belongs to Live, not the set, and no API reads it. The tell is `automation_state` reading 1 straight after a copy that wrote a lane.

From that asymmetry, their route for writing a lane under an existing Arrangement clip:

1. Make a temporary Session clip on the same track, as long as the target clip, and write the envelope into it.
2. Park: duplicate the target Arrangement clip to a time past the end of the set.
3. Stamp: duplicate the temporary clip onto the target's position. This writes the lane and replaces the target with an empty clip.
4. Put back: duplicate the parked clip onto the original position. The clip returns with a new id and the lane is untouched.
5. Delete the parked copy and the temporary clip.

Between steps 3 and 4 the parked copy is the only one holding the original clip. They keep it and report its position if step 4 fails.

**Run here on 2026-12-21**, Live 12.4.17, with `scripts/stamp_automation_experiment.py` on a scratch set: one audio track holding one unwarped 120-beat clip, Lock Envelopes off. The track state the bridge read after each step:

- Temporary clip created from a silent file and warped: 600 beats long.
- Volume envelope of five points written with `create_event` and read back with `value_at_time`: every value matched.
- Park, copying the Arrangement clip to beat 616: `automation_state` stayed 0.
- Stamp, copying the temporary clip to beat 0: `automation_state` became 1, and the temporary clip replaced the original over its whole span.
- Put back, copying the parked clip to beat 0: the original returned at 0 to 120, still unwarped, `automation_state` still 1. The temporary clip's remainder sat at 120 to 600.
- After deleting the parked copy, the remainder and the temporary Session clip: one clip, 0 to 120, unwarped, `automation_state` 1.

The same run repeated on a plugin parameter gave the same outcome: a configured parameter of a third-party VST3 equaliser sitting inside an Audio Effect Rack, addressed as `track:0/device:0/chain:0/device:0/parameter:1`. Its `automation_state` went from 0 to 1 at the stamp and stayed 1 through put back and cleanup, and the envelope read back exactly in the parameter's 0 to 1 range. `clip.write_session_envelope` takes that reference as `parameter_ref`; without one it targets the track's mixer volume.

A first attempt parked the copy at beat 136, inside the 600 beats the temporary clip went on to cover, and the stamp replaced the parked copy too. The stamp replaces everything under the temporary clip's full length, so either the temporary clip is trimmed to the target's length or the park position has to lie beyond it. The run above did the second.

The volume lane was then looked at in Live: flat, a straight ramp down, held, a straight ramp back, at the four times written.

Still open: the plugin parameter's lane has not been looked at yet. Trimming the temporary clip to the target's length is not built. Clips hours long are untested.

Neither route replaces the other. The set-file route is proven and suits a one-off job on a set that will be reopened and rendered anyway. Its worst case is a copy that does not open. The Session route is the better feature for a live bridge if the first point can be solved cleanly. Its worst case is a carrier clip on top of the user's audio in the working set.

### Clip envelopes on an Arrangement clip, tried 2026-12-21

The idea: skip track automation and put the ride on the recording's own clip, one envelope per clip.

- An unwarped Arrangement audio clip showed only a Sample tab in the clip view. Turning Warp on made the Envelopes tab appear. Live's manual chapter on clip envelopes does not state this; it was observed on 12.4.17.
- With Warp on and a Clip Gain envelope drawn by hand, the bridge read `has_envelopes` true and `automation_envelopes` still empty. So that list did not expose a clip gain envelope on an Arrangement clip. Whether it lists a mixer or device envelope there, or anything on a Session clip, is untested.
- The envelope is relative: its values are a percentage of the clip's gain, so it can only turn the level down from where it is set.

For a recording that has to stay unwarped this route is closed, and in the one case tried Python could not see the envelope either.

### Set-file route, tried 2026-12-20

A five-point volume ride was inserted into a copy of a set saved by Live 12.4.5. Only the track's empty envelope list was replaced; every other character of the XML is unchanged. The copy parses, and the envelope points at the track's mixer volume. Opened in Live 12.4.17, the track's volume lane shows the ride as a solid automation line: flat, down, held, back up. With the copy open, the bridge read `automation_state` 1 on that track's volume and 0 on an untouched track's; the same parameter had read 0 in the original set. Hearing it play back was not confirmed.

The file and the API use different scales for the same fader. The file stores linear gain, 1 at 0 dB. The API reported 0.85 for that fader at 0 dB. Anything that writes through one and verifies through the other has to convert.

The copy has to be saved inside the original's Project folder. The test copy was saved elsewhere, and one clip went offline: the set refers to its cropped and consolidated samples relative to the Project (`RelativePathType` 3, for example `Samples/Processed/Crop/...`), and Live did not fall back to the absolute path stored beside it. Samples referred to from outside the Project (`RelativePathType` 1) loaded normally.

What the file holds, for a track with no automation:

```xml
<AutomationEnvelopes>
    <Envelopes />
</AutomationEnvelopes>
```

What was written in its place. `PointeeId` is the `Id` of the `AutomationTarget` under the track's `DeviceChain/Mixer/Volume`. The first event sits at Live's start-of-time value and carries the initial level. Times are in beats; mixer volume values are linear gain, with 1 at 0 dB.

```xml
<AutomationEnvelopes>
    <Envelopes>
        <AutomationEnvelope Id="0">
            <EnvelopeTarget>
                <PointeeId Value="8638" />
            </EnvelopeTarget>
            <Automation>
                <Events>
                    <FloatEvent Id="1" Time="-63072000" Value="1" />
                    <FloatEvent Id="2" Time="64" Value="1" />
                    <FloatEvent Id="3" Time="128" Value="0.5011872336" />
                    <FloatEvent Id="4" Time="192" Value="0.5011872336" />
                    <FloatEvent Id="5" Time="256" Value="1" />
                </Events>
                <AutomationTransformViewState>
                    <IsTransformPending Value="false" />
                    <TimeAndValueTransforms />
                </AutomationTransformViewState>
            </Automation>
        </AutomationEnvelope>
    </Envelopes>
</AutomationEnvelopes>
```

The shape was copied from the two envelopes Live had already written in the same file, for tempo and time signature.

## Tool shape, if this is built

The hard constraints already decide most of it: an explicit tool, `dry_run`, a patch preview, typed errors.

```python
write_arrangement_automation(
    parameter_ref="...",
    points=[
        {"beat": 0, "value": 0.0},
        {"beat": 1024, "value": 0.0},
        {"beat": 1152, "value": 1.8},
    ],
    dry_run=True,
)
```

A dedicated Utility device placed ahead of the chain is a good target for generated gain rides: the automation stays separate from anything the user drew and can be deleted in one move.

## Next checks

- Play the test copy across the ride and confirm the level change is audible.
- Read an envelope Live wrote for a device parameter, to confirm the same shape holds beyond mixer volume, tempo and time signature.
- In a scratch set, call `automation_envelope(parameter)` on a Session clip and on an Arrangement clip and record what each returns.
- With an envelope in hand, list its members and those of one envelope event.
- Session route: look at the stamped lane, or read it from the saved set file, and compare it with the points written.
- Session route: trim the temporary clip to the target clip's length before stamping, then repeat the run with other clips on the same track.
- Session route: repeat on a recording hours long.
- The vendored index covers the Max LOM only. A second index generated from the Python runtime, one member listing per class, would catch members like these without anyone having to stumble on them.
