"""Low latency capture of the user's default input, with a compatible fallback."""
from contextlib import contextmanager
import re


def profiles(sd):
    # Never switch to an unrelated input (e.g. a loopback device).
    try:
        default=sd.query_devices(kind="input")
        def normalized(name):
            return re.sub(r"[\s（）()]","",name).casefold()
        host=next(x for x in sd.query_hostapis() if x["name"]=="Windows WASAPI")
        index=host["default_input_device"]
        if index is not None and index>=0:
            wasapi=sd.query_devices(index)
            name=normalized(wasapi["name"])
            if (name and name==normalized(default["name"]) and wasapi["max_input_channels"]>0 and
                    not re.search(r"stereomix|loopback|立体声混音",name)):
                settings=sd.WasapiSettings(auto_convert=True)
                sd.check_input_settings(device=index,samplerate=16000,channels=1,dtype="int16",extra_settings=settings)
                yield "WASAPI",dict(device=index,extra_settings=settings,latency="low")
    except Exception:
        pass
    yield "default",dict(latency="low")
    yield "buffered",dict(latency=.12)


@contextmanager
def capture_stream(sd,callback,*,skip=()):
    last=None
    for name,params in profiles(sd):
        if name in skip:
            continue
        stream=None
        try:
            stream=sd.RawInputStream(samplerate=16000,channels=1,dtype="int16",blocksize=320,
                                     callback=callback,**params)
            stream.start()
        except Exception as exc:
            last=exc
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
            continue
        try:
            yield name
        finally:
            stream.close()
        return
    raise RuntimeError("no microphone profile available") from last
