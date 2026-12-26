import numpy as np

from stt import LiveTranscriber, SAMPLE_RATE


def fake_transcribe(audio, lang):
    return f"{audio.size // SAMPLE_RATE}s"


def test_live_transcriber_grows_and_commits():
    t = LiveTranscriber("de", step_s=2, window_s=6, transcribe_fn=fake_transcribe)
    one_second = (np.zeros(SAMPLE_RATE, dtype=np.int16)).tobytes()
    outputs = [t.feed(one_second) for _ in range(8)]
    # updates only every 2 seconds
    assert outputs[0] is None and outputs[1] == "2s"
    # after the 6 s window the text is committed and a new window starts
    assert t.committed == "6s"
    assert t.text.startswith("6s")
