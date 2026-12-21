class MidiNoteSpecification:
    def __init__(self, **fields):
        vars(self).update(fields)


class Clip:
    MidiNoteSpecification = MidiNoteSpecification


class EnvelopeEvent:
    def __init__(self, time, value):
        self.time = time
        self.value = value


class Envelope:
    EnvelopeEvent = EnvelopeEvent
