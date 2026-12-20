class MidiNoteSpecification:
    def __init__(self, **fields):
        vars(self).update(fields)


class Clip:
    MidiNoteSpecification = MidiNoteSpecification
