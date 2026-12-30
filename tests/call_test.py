"""Stepping aside for a call, coming back after it, and the listening loop. Stand-ins for the speaker and the microphone."""
import pathlib, queue, tempfile, threading, time
import numpy as np
import common
from common import ok

common.setup()
import jarvis as J
tmp = pathlib.Path(tempfile.mkdtemp())
J.state.clear(); J.save_state = lambda: None; J.CONTROL_SOCK = tmp / "control.sock"
logged = []
real_log = J.log
J.log = lambda m: (logged.append(m), print("      log:", m[:150]))
played = []
class FakeOut:
    def __init__(self, samplerate, **k): self.sr = samplerate
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def write(self, x): time.sleep(len(x) / self.sr)
J.sd.OutputStream = FakeOut
class FakeKokoro:
    def create(self, text, **k):
        played.append((time.monotonic(), text)); return np.zeros(int(24000 * 0.25 * max(1, len(text.split()))), dtype=np.float32), 24000
j = J.Jarvis(speak=True, dry=True); j.speaker.kokoro = FakeKokoro()
threading.Thread(target=j._background, daemon=True).start()
def quiet():
    while j.speaker.audible(): time.sleep(0.05)

print("== 1. speech waits during a call and is said after")
j._step_away("Microsoft Teams")
j.speaker.say("The disk check is done."); time.sleep(1.0)
ok("nothing spoken during the call", not played)
j.announcements.append(("agent-1", "The report agent is finished.", "The report agent is finished.", False)); time.sleep(2.2)
ok("background result not read during the call", len(j.announcements) == 1 and not played)
ok("status says on a call", "on a call: Microsoft Teams" in j.op_mic())
j._come_back(); time.sleep(0.3); quiet(); time.sleep(2.5); quiet()
ok("held words spoken after the call", any("disk check" in t for _, t in played))
ok("background result read after the call", any("report agent" in t for _, t in played) and not j.announcements)
ok("status no longer says on a call", "on a call" not in j.op_mic())     # this stand-in has no microphone watcher, so it cannot say "listening"

print("== 2. a call starting while Jarvis is talking cuts the speech")
played.clear()
j.speaker.say("One two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen."); time.sleep(0.8)
j._step_away("Chrome"); time.sleep(0.4)
ok("stopped talking", not j.speaker.talking())
ok("cut-off note left for the model", any("cut off" in m for m in logged))
j._come_back(); quiet()

print("== 3. the helper loop: stops for a call, starts after, restarts after a fault")
class FakeProc:
    def __init__(self): self.dead = False
    def poll(self): return 0 if self.dead else None
    def wait(self, t=None): return 0
    def terminate(self): self.dead = True
class FakeHelper:
    def __init__(self): self.pcm, self.proc, self.starts, self.ready = queue.Queue(), None, 0, threading.Event()
    def alive(self): return self.proc is not None and not self.proc.dead
    def start(self):
        self.proc = FakeProc(); self.starts += 1; self.ready.set()
        threading.Thread(target=self._feed, args=(self.proc,), daemon=True).start(); return True
    def _feed(self, proc):
        while not proc.dead:
            self.pcm.put((b"x" * 1024, time.monotonic())); time.sleep(0.02)
        self.pcm.put((None, proc))
    def stop_process(self):
        if self.alive(): self.proc.terminate()
h = FakeHelper(); got = []
def pump():
    for data, t in J.helper_chunks(h): got.append(time.monotonic())
threading.Thread(target=pump, daemon=True).start()
for _ in range(50):                  # up to 5 s, for a busy machine
    if len(got) > 5: break
    time.sleep(0.1)
ok("starts and delivers sound", h.starts == 1 and len(got) > 5)
J.MIC_AWAY.set(); h.stop_process(); time.sleep(0.5); n = len(got); time.sleep(1.0)
ok("call: helper stays stopped, no sound delivered", not h.alive() and len(got) == n and h.starts == 1)
J.MIC_AWAY.clear(); time.sleep(0.8)
ok("after the call: started again and delivering", h.alive() and h.starts == 2 and len(got) > n)
ok("no fault logged for a deliberate stop", not any("stopped; starting it again" in m for m in logged))
h.proc.terminate(); time.sleep(2.0)
ok("a fault: restarted and logged", h.alive() and h.starts == 3 and any("stopped; starting it again" in m for m in logged))
J.MIC_AWAY.set(); time.sleep(0.5); h2 = h.starts; time.sleep(1.5)
ok("call found by the loop itself: helper stopped", not h.alive() and h.starts == h2)
J.MIC_AWAY.clear(); time.sleep(0.6); ok("back again", h.alive())

print("== 4. the listening loop still hears a request, and drops half-heard sound after a call")
heard, clip = [], common.spoken_clip()
j.handle_utterance = lambda pcm, t_start, over, spoken=0: heard.append(len(pcm))
j.run(J.wav_chunks(clip))
ok("a spoken clip reaches the handler", len(heard) == 1)
heard.clear()
def split():
    chunks = list(J.wav_chunks(clip))
    half = len(chunks) // 3
    yield from chunks[:half]
    j.mic_epoch += 1                    # a call came and went in the middle of a sentence
    yield from [(b"\0\0" * 512, time.monotonic())] * 80
j.run(split())
ok("half a sentence from before a call is thrown away", not heard)
