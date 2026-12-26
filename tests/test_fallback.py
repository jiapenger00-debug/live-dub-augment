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


class Flaky:
    """Fails once (the quota is exhausted), then works again (quota restored)."""

    def __init__(self):
        self.calls = 0

    def synth(self, *a, **kw):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("MiniMax 1008 insufficient balance")
        return {"ok": True, "primary": True}


def test_with_fallback_switches_once_and_sticks():
    made = []
    boom = Boom()
    w = WithFallback(boom, lambda: (made.append(1) or Echo()), "voxcpm", retry_s=999)
    assert w.synth("x") == {"ok": True, "text": "x"}
    assert len(made) == 1
    assert w.synth("y") == {"ok": True, "text": "y"}
    assert len(made) == 1          # the fallback backend is loaded once
    assert boom.calls == 1         # within the heartbeat interval the primary is not retried


def test_with_fallback_heartbeat_switches_back():
    made = []
    flaky = Flaky()
    w = WithFallback(flaky, lambda: (made.append(1) or Echo()), "voxcpm", retry_s=0)
    assert w.synth("x") == {"ok": True, "text": "x"}      # primary failed -> fallback
    assert w.primary_down and w.fallback is not None
    assert w.synth("y") == {"ok": True, "primary": True}  # heartbeat: primary is back
    assert not w.primary_down and w.fallback is None       # switched back, local model released
    assert w.synth("z") == {"ok": True, "primary": True}
    assert len(made) == 1
