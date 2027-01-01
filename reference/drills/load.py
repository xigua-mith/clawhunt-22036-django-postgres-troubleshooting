"""极简压测工具（仅标准库）。统计状态码与延迟。

python load.py URL [-n 总请求数] [-c 并发] [-X 方法] [--gap 最小,最大] [--burst]
"""
import argparse
import collections
import random
import threading
import time
import urllib.error
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument("url")
parser.add_argument("-n", type=int, default=1)
parser.add_argument("-c", type=int, default=1)
parser.add_argument("-X", dest="method", default="GET")
parser.add_argument("--gap", default="0,0", help="每次请求后的随机停顿（秒）")
parser.add_argument("--burst", action="store_true", help="所有线程同时发请求，再一起停顿")
parser.add_argument("--timeout", type=float, default=70)
parser.add_argument("--expect", default="200", help="允许的 HTTP 状态码，以逗号分隔")
parser.add_argument("--require", default="", help="必须至少出现一次的 HTTP 状态码")
args = parser.parse_args()
if args.c < 1 or args.n < 1 or (args.burst and args.n % args.c):
    parser.error("并发和请求量须为正，突发模式请求量须是并发数的整数倍")
low, high = map(float, args.gap.split(","))

lock = threading.Lock()
left = args.n
codes = collections.Counter()
times = []

if args.burst:
    args.n -= args.n % args.c  # 每轮恰好每个线程一次
    left = args.n


def once():
    data = b"{}" if args.method == "POST" else None
    request = urllib.request.Request(args.url, data=data, method=args.method)
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            response.read()
            code = response.status
    except urllib.error.HTTPError as exc:
        code = exc.code
    except Exception as exc:
        code = type(exc).__name__
    return code, time.monotonic() - started


pause = 0.0


def next_round():
    global pause
    pause = random.uniform(low, high)


barrier = threading.Barrier(args.c, action=next_round)


def loop():
    global left
    while True:
        if args.burst:
            barrier.wait()
            time.sleep(pause)
        with lock:
            if left <= 0:
                return
            left -= 1
        code, elapsed = once()
        with lock:
            codes[code] += 1
            times.append(elapsed)
        if high and not args.burst:
            time.sleep(random.uniform(low, high))


began = time.monotonic()
threads = [threading.Thread(target=loop) for _ in range(args.c)]
[thread.start() for thread in threads]
[thread.join() for thread in threads]
times.sort()
summary = " ".join(f"{code}:{count}" for code, count in sorted(codes.items(), key=str))
print(
    f"请求 {args.n} 并发 {args.c} | 状态码 {summary} | "
    f"p50 {times[len(times) // 2]:.2f}s p95 {times[int(len(times) * 0.95)]:.2f}s 最大 {times[-1]:.2f}s | "
    f"总耗时 {time.monotonic() - began:.1f}s"
)

observed = set(map(str, codes))
allowed = set(args.expect.split(","))
required = set(filter(None, args.require.split(",")))
if len(times) != args.n or observed - allowed or required - observed:
    raise SystemExit(f"压测未通过：允许 {sorted(allowed)}，实际 {sorted(observed)}，缺少 {sorted(required - observed)}")
