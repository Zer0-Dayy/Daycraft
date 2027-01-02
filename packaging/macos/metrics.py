"""Sample idle CPU and RSS of the app and its newly launched WebKit processes."""

import subprocess
import sys
import time


def processes():
    lines = subprocess.check_output(["ps", "-axo", "pid=,rss=,time=,comm="], text=True)
    result = {}
    for line in lines.splitlines():
        fields = line.strip().split(None, 3)
        if len(fields) != 4:
            continue
        pid, rss, cpu, path = fields
        if "com.apple.WebKit." in path or path.endswith("Daycraft"):
            seconds = 0
            for field in cpu.split(":"):
                seconds = seconds * 60 + float(field)
            result[int(pid)] = (int(rss), seconds)
    return result


baseline = processes()
app = subprocess.Popen([sys.argv[1], "--smoke-test"], stdout=subprocess.PIPE, text=True)
verified = False
try:
    for line in app.stdout:
        print(line, end="", flush=True)
        if "WKWebView, PDF and encrypted ZIP verified" in line:
            verified = True
            time.sleep(2)
            start = time.monotonic()
            before = processes()
            time.sleep(5)
            after = processes()
            elapsed = time.monotonic() - start
            active = (before.keys() & after.keys()) - baseline.keys()
            if app.pid in active:
                rss = sum(after[i][0] for i in active) / 1024
                cpu = sum(after[i][1] - before[i][1] for i in active) * 100 / elapsed
                print(f"Sampled {len(active)} processes, {rss:.1f} MiB summed RSS, {cpu:.1f}% CPU")
    assert app.wait(timeout=15) == 0 and verified
finally:
    if app.poll() is None:
        app.kill()
        app.wait()
