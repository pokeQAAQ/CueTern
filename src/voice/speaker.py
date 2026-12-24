"""One Windows prompt per worker. Only anonymous pipes connect it to a call."""
import ctypes
import sys


def render(text):
    import pythoncom
    import win32com.client as com
    pythoncom.CoInitialize()
    try:
        return _render(com, text)
    finally:
        pythoncom.CoUninitialize()


def _render(com, text):
    speaker = com.Dispatch("SAPI.SpVoice")
    stream = com.Dispatch("SAPI.SpMemoryStream")
    stream.Format.Type = 18
    speaker.AudioOutputStream = stream
    voices = speaker.GetVoices("Language=804")
    if voices.Count:
        speaker.Voice = voices.Item(0)
    speaker.Rate = 2
    speaker.Speak(text, 16)  # SPF_IS_NOT_XML
    return bytes(stream.GetData())


if __name__ == "__main__":
    # A native speech engine can fail abruptly. Keep error dialogs and COM
    # objects out of the long-lived task and recognition process.
    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)
    try:
        raw = sys.stdin.buffer.read(1025)
        if not 0 < len(raw) <= 1024 or b"\x00" in raw:
            sys.exit(2)
        data = render(raw.decode("utf-8"))
        if not 3200 <= len(data) <= 15 * 32000 or len(data) % 2:
            sys.exit(3)
        sys.stdout.buffer.write(data)
    except Exception:
        sys.exit(1)
