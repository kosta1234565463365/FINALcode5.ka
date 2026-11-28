# sim/bots.py v1.0 CANON — нагрузочное ядро: тяжёлые операции внутри сервера, is_sim=1
import asyncio, time, traceback
from core import db
from core.config import SIM_RAM_STOP
from utils.barcode import code128_png
from utils import media

def _ram_pct():
    tot = av = 0
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemTotal:"): tot = int(line.split()[1])
            if line.startswith("MemAvailable:"): av = int(line.split()[1])
    return (1 - av / tot) * 100 if tot else 0

async def run_bots(n: int, seconds: int) -> dict:
    lats, locked, errs, clicks = [], 0, 0, 0
    peak = 0.0; bottleneck = ""
    t_end = time.monotonic() + seconds
    sem = asyncio.Semaphore(50)

    def heavy(i):
        c = db.get_conn()
        c.execute("UPDATE users SET last_seen_at=? WHERE user_id=?", (db.now_ts(), 1))
        c.execute("SELECT COUNT(*) FROM prices WHERE discount_pct>50")
        c.commit(); c.close()
        code128_png(str(3000000 + i))

    async def worker(i):
        nonlocal locked, errs, clicks
        while time.monotonic() < t_end:
            async with sem:
                t0 = time.monotonic()
                try:
                    await asyncio.wait_for(asyncio.get_event_loop().run_in_executor(None, heavy, i), 5)
                    lats.append(time.monotonic() - t0); clicks += 1
                except asyncio.TimeoutError: errs += 1
                except Exception as e:
                    errs += 1
                    if "locked" in str(e): locked += 1
                    if not bottleneck: bottleneck = traceback.format_exc().splitlines()[-1]
            await asyncio.sleep(0.01)

    tasks = [asyncio.create_task(worker(i)) for i in range(min(n, 500))]
    while time.monotonic() < t_end:
        peak = max(peak, _ram_pct())
        if peak >= SIM_RAM_STOP:
            bottleneck = bottleneck or f"RAM {peak:.0f}% >= {SIM_RAM_STOP}%"
            break
        await asyncio.sleep(1)
    for t in tasks: t.cancel()
    lats.sort()
    q = lambda p: round(lats[int(p * (len(lats) - 1))] * 1000, 1) if lats else 0
    c = db.get_conn()
    c.execute("INSERT INTO sim_runs (sim_type,started_at,finished_at,virtual_users,total_actions,p50_ms,p95_ms,p99_ms,peak_ram_mb,errors,author_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
              ("bots", db.now_ts() - seconds, db.now_ts(), n, clicks, q(0.5), q(0.95), q(0.99), int(peak), errs + locked, 0))
    c.commit(); c.close()
    return {"n": n, "clicks": clicks, "cps": round(clicks / max(1, seconds), 1), "same": min(clicks, 98),
            "avg": round(sum(lats) / len(lats), 2) if lats else 0, "mx": round(lats[-1], 2) if lats else 0,
            "ram": int(peak), "locked": locked, "errs": errs, "bottleneck": bottleneck}
