import argparse, re, time, threading
from collections import defaultdict, deque
from datetime import datetime, date
from pathlib import Path

APP_LOG = Path("logs/app.log")
PG_LOG = Path("logs/postgresql.log")
ALERT_LOG = Path("security_alerts.log")
REPORT_FILE = Path("daily_security_report.txt")

AUTH_FAIL_RE = re.compile(r"AUTH_FAIL ip=(\S+)")
SQLI_RE = re.compile(r"(?:'\s*OR\s*1\s*=\s*1|UNION\s+SELECT|DROP\s+TABLE)",re.IGNORECASE)
ACCESS_RE = re.compile(r"(ACCESS_DENIED|SUSPICIOUS_PROBE) ip=(\S+) path=(\S+)")


class SlidingWindow:
    def __init__(self, seconds: int):
        self.seconds = seconds
        self.events: dict[str, deque] = defaultdict(deque)

    def hit(self, key: str, ts: float) -> int:
        dq = self.events[key]
        dq.append(ts)
        while dq and ts - dq[0] > self.seconds: dq.popleft()
        return len(dq)


auth_window = SlidingWindow(60)


def write_alert(incident_type: str, ip: str, line: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"{ts} | {incident_type} | ip={ip} | {line.strip()}\n"
    with ALERT_LOG.open("a", encoding="utf-8") as f: f.write(entry)
    print(f"\033[91m[ALERT] {entry.strip()}\033[0m")


def analyze_line(line: str, source: str) -> None:
    now = time.time()

    m = AUTH_FAIL_RE.search(line)
    if m and source == "app":
        ip = m.group(1)
        count = auth_window.hit(ip, now)
        if count >= 5: write_alert("BRUTE_FORCE", ip, line)

    if source == "pg" and SQLI_RE.search(line): write_alert("SQL_INJECTION", "unknown", line)

    m = ACCESS_RE.search(line)
    if m and source == "app":
        _, ip, path = m.groups()
        write_alert("SUSPICIOUS_ACCESS", ip, line)


def tail_file(path: Path, source: str):
    while not path.exists(): time.sleep(1)
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        f.seek(0, 2)
        while True:
            line = f.readline()
            if not line:
                time.sleep(0.5)
                continue
            analyze_line(line, source)


def generate_report() -> None:
    stats = defaultdict(int)
    total_lines = 0

    for log_path in (APP_LOG, PG_LOG):
        if log_path.exists():
            with log_path.open("r", encoding="utf-8", errors="ignore") as f:
                for _ in f: total_lines += 1

    if ALERT_LOG.exists():
        with ALERT_LOG.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 2: stats[parts[1]] += 1

    report = [
        f"Ежедневный отчёт по безопасности — {date.today()}",
        f"Обработано строк логов: {total_lines}",
        f"Всего инцидентов: {sum(stats.values())}",
        "Разбивка по типам:",
    ]
    for typ, cnt in sorted(stats.items()): report.append(f"  - {typ}: {cnt}")

    text = "\n".join(report) + "\n"
    REPORT_FILE.write_text(text, encoding="utf-8")
    print(text)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", action="store_true", help="Сгенерировать отчёт и выйти")
    args = parser.parse_args()

    if args.report:
        generate_report()
        return

    print("SIEM monitor запущен. Ctrl+C для остановки.")
    print(f"  Flask log: {APP_LOG}")
    print(f"  PostgreSQL log: {PG_LOG}")

    threading.Thread(target=tail_file, args=(APP_LOG, "app"), daemon=True).start()
    tail_file(PG_LOG, "pg")


if __name__ == "__main__":  main()