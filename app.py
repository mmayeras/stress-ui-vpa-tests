#!/usr/bin/env python3
"""
Simple webapp to generate CPU and RAM load. Tunable initial load via env:
  INIT_TYPE=none|cpu|ram|both  INIT_CPU_THREADS  INIT_RAM_MB  INIT_DURATION
"""
import os
import multiprocessing
import threading
import time
from flask import Flask, request, jsonify, redirect, url_for

app = Flask(__name__)

# Shared state: CPU workers are processes (one process = one full core)
_mp_ctx = multiprocessing.get_context("spawn")
cpu_processes = []
ram_buffers = []

# Timer: when load will auto-stop (epoch time); None = no auto-stop
_load_end_lock = threading.Lock()
_load_end_time = None


def _cpu_burn_worker():
    """Run in a separate process; burns one full core (no GIL)."""
    while True:
        _ = sum(i * i for i in range(500000))


def start_cpu_load(cores: int):
    """Start N CPU-heavy processes so we use N full cores."""
    global cpu_processes
    for p in cpu_processes:
        if p.is_alive():
            p.terminate()
            p.join(timeout=2)
    cpu_processes = []
    for _ in range(cores):
        p = _mp_ctx.Process(target=_cpu_burn_worker, daemon=True)
        p.start()
        cpu_processes.append(p)


def start_ram_load(mb: int):
    global ram_buffers
    ram_buffers.clear()
    for _ in range(mb):
        ram_buffers.append(bytearray(1024 * 1024))


def stop_all():
    global cpu_processes, ram_buffers, _load_end_time
    with _load_end_lock:
        _load_end_time = None
    for p in cpu_processes:
        if p.is_alive():
            p.terminate()
            p.join(timeout=2)
    cpu_processes = []
    ram_buffers.clear()


@app.route("/")
def index():
    return """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Stress UI</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600&family=Outfit:wght@400;600;700&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #0f0f12;
      --surface: #18181c;
      --border: #2a2a30;
      --text: #e4e4e7;
      --muted: #71717a;
      --accent: #22c55e;
      --accent-hover: #16a34a;
      --danger: #ef4444;
      --danger-hover: #dc2626;
    }
    * { box-sizing: border-box; }
    body {
      font-family: 'Outfit', sans-serif;
      background: var(--bg);
      color: var(--text);
      margin: 0;
      min-height: 100vh;
      padding: 2rem 1rem;
      line-height: 1.5;
    }
    .wrap { max-width: 420px; margin: 0 auto; }
    h1 {
      font-size: 1.75rem;
      font-weight: 700;
      margin: 0 0 0.25rem 0;
      letter-spacing: -0.02em;
    }
    .sub { color: var(--muted); font-size: 0.95rem; margin-bottom: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 1.25rem 1.5rem;
      margin-bottom: 1rem;
    }
    .card h2 { font-size: 0.8rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin: 0 0 1rem 0; }
    .status-row { display: flex; align-items: center; justify-content: space-between; gap: 1rem; margin-bottom: 0.75rem; }
    .status-row:last-child { margin-bottom: 0; }
    .status-label { color: var(--muted); font-size: 0.9rem; }
    .status-value { font-family: 'JetBrains Mono', monospace; font-weight: 600; }
    .status-value.active { color: var(--accent); }
    .timer {
      font-family: 'JetBrains Mono', monospace;
      font-size: 1.5rem;
      font-weight: 600;
      color: var(--accent);
      padding: 0.5rem 0;
    }
    .timer.idle { color: var(--muted); font-size: 0.95rem; }
    form { display: grid; gap: 1rem; }
    label { display: block; }
    label span { display: block; color: var(--muted); font-size: 0.85rem; margin-bottom: 0.35rem; }
    input, select {
      width: 100%;
      padding: 0.6rem 0.75rem;
      font-family: 'JetBrains Mono', monospace;
      font-size: 0.95rem;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      color: var(--text);
    }
    input:focus, select:focus { outline: none; border-color: var(--accent); }
    .btn {
      font-family: 'Outfit', sans-serif;
      font-weight: 600;
      padding: 0.75rem 1.25rem;
      border: none;
      border-radius: 8px;
      cursor: pointer;
      font-size: 0.95rem;
      transition: background 0.15s;
    }
    .btn-primary { background: var(--accent); color: #0a0a0a; }
    .btn-primary:hover { background: var(--accent-hover); }
    .btn-danger { background: var(--danger); color: #fff; margin-top: 0.5rem; }
    .btn-danger:hover { background: var(--danger-hover); }
    .footer { margin-top: 1.5rem; color: var(--muted); font-size: 0.8rem; }
  </style>
</head>
<body>
  <div class="wrap">
    <h1>Stress UI</h1>
    <p class="sub">Generate CPU and RAM load on this container.</p>

    <div class="card">
      <h2>Current status</h2>
      <div class="status-row">
        <span class="status-label">CPU cores</span>
        <span class="status-value" id="cpu-cores">0</span>
      </div>
      <div class="status-row">
        <span class="status-label">RAM (MB)</span>
        <span class="status-value" id="ram-mb">0</span>
      </div>
      <div class="status-row">
        <span class="status-label">Time remaining</span>
        <span class="timer idle" id="timer">—</span>
      </div>
    </div>

    <div class="card">
      <h2>Start load</h2>
      <form action="/start" method="post">
        <label><span>Type</span>
          <select name="type">
            <option value="cpu">CPU only</option>
            <option value="ram">RAM only</option>
            <option value="both">CPU + RAM</option>
          </select>
        </label>
        <label><span>CPU cores (full core each)</span>
          <input type="number" name="threads" min="1" max="32" value="1">
        </label>
        <label><span>RAM (MB)</span>
          <input type="number" name="ram_mb" min="64" max="4096" value="256" step="64">
        </label>
        <label><span>Duration (seconds, 0 = forever)</span>
          <input type="number" name="duration" min="0" value="60">
        </label>
        <button type="submit" class="btn btn-primary">Start load</button>
      </form>
      <form action="/stop" method="post">
        <button type="submit" class="btn btn-danger">Stop all</button>
      </form>
    </div>

    <p class="footer">Initial load: env INIT_TYPE, INIT_CPU_THREADS, INIT_RAM_MB, INIT_DURATION</p>
  </div>

  <script>
    function fmtTime(s) {
      if (s == null) return '—';
      if (s <= 0) return '0s';
      var m = Math.floor(s / 60), sec = s % 60;
      return m ? m + 'm ' + sec + 's' : sec + 's';
    }
    function poll() {
      fetch('/status').then(function(r) { return r.json(); }).then(function(d) {
        document.getElementById('cpu-cores').textContent = d.cpu_cores;
        document.getElementById('ram-mb').textContent = d.ram_mb;
        var el = document.getElementById('timer');
        if (d.remaining_seconds != null) {
          el.textContent = fmtTime(d.remaining_seconds);
          el.classList.remove('idle');
          if (d.remaining_seconds <= 0) el.classList.add('idle');
        } else {
          el.textContent = '—';
          el.classList.add('idle');
        }
      }).catch(function() {});
    }
    poll();
    setInterval(poll, 1000);
  </script>
</body>
</html>
"""


@app.route("/start", methods=["POST"])
def start():
    load_type = request.form.get("type", "cpu")
    threads = int(request.form.get("threads", 2))
    ram_mb = int(request.form.get("ram_mb", 256))
    duration = int(request.form.get("duration", 60))

    stop_all()

    if load_type in ("cpu", "both"):
        start_cpu_load(threads)
    if load_type in ("ram", "both"):
        start_ram_load(ram_mb)

    if duration > 0:
        with _load_end_lock:
            _load_end_time = time.time() + duration
        def stop_after():
            time.sleep(duration)
            stop_all()
        threading.Thread(target=stop_after, daemon=True).start()

    if request.form.get("ajax"):
        return jsonify(ok=True, type=load_type, cpu_cores=threads, ram_mb=ram_mb, duration=duration)
    return redirect(url_for("index"))


@app.route("/stop", methods=["POST", "GET"])
def stop():
    stop_all()
    if request.method == "GET" or not request.form.get("ajax"):
        return redirect(url_for("index"))
    return jsonify(ok=True)


@app.route("/status")
def status():
    with _load_end_lock:
        end_time = _load_end_time
    remaining = None
    if end_time is not None:
        remaining = max(0, int(end_time - time.time()))
    return jsonify(
        cpu_cores=len(cpu_processes),
        ram_mb=len(ram_buffers),
        remaining_seconds=remaining,
    )


def run_initial_load():
    """Start initial load from env (INIT_TYPE, INIT_CPU_THREADS, INIT_RAM_MB, INIT_DURATION)."""
    init_type = os.environ.get("INIT_TYPE", "none").lower()
    if init_type == "none":
        return
    threads = int(os.environ.get("INIT_CPU_THREADS", "2"))
    ram_mb = int(os.environ.get("INIT_RAM_MB", "256"))
    duration = int(os.environ.get("INIT_DURATION", "60"))

    if init_type in ("cpu", "both"):
        start_cpu_load(threads)
    if init_type in ("ram", "both"):
        start_ram_load(ram_mb)

    if duration > 0:
        with _load_end_lock:
            _load_end_time = time.time() + duration
        def stop_after():
            time.sleep(duration)
            stop_all()
        threading.Thread(target=stop_after, daemon=True).start()


if __name__ == "__main__":
    run_initial_load()
    app.run(host="0.0.0.0", port=8080)
