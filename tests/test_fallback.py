from dubsvc.server import WithFallback


class Boom:
    def __init__(self):
        self.calls = 0

    def synth(self, *a, **kw):
        self.calls += 1
        raise RuntimeError("MiniMax 1008 insufficient balance")


class Echo:
    def synth(self, *a, **kw):
        return {"ok": True, "text": a[0]}


def test_with_fallback_switches_once_and_sticks():
    made = []
    boom = Boom()
    w = WithFallback(boom, lambda: (made.append(1) or Echo()), "voxcpm")
    assert w.synth("x") == {"ok": True, "text": "x"}
    assert len(made) == 1
    assert w.synth("y") == {"ok": True, "text": "y"}
    assert len(made) == 1          # the fallback backend is loaded once
    assert boom.calls == 1         # primary is not retried once it failed
