"""What only the tests ask of talkback.py. Not a test itself."""
import talkback


def _strip_for_speech(text):
    return talkback._marked_strip(text).replace("\0", ",")


def _reset_pacing_state():
    """Clear pacing memory."""
    with talkback._PACE_LOCK:
        talkback._LAST_REQUEST.clear()
        talkback._REST_UNTIL.clear()
        talkback._LAST_KEY.clear()
