#!/usr/bin/env python3
"""Mail a usage report made from Slurm accounting data.

daily    jobs per state, partition and user for yesterday
weekly   CPU and memory efficiency for the last seven days
monthly  cost per account for the previous month
"""

import argparse
import configparser
import datetime as dt
import re
import smtplib
import subprocess
from collections import Counter, defaultdict
from email.message import EmailMessage
from pathlib import Path

FIELDS = "JobID,User,Account,Partition,State,ElapsedRaw,TotalCPU,AllocCPUS,AllocTRES,MaxRSS"
UNITS = {"": 1 / 1024**3, "K": 1 / 1024**2, "M": 1 / 1024, "G": 1, "T": 1024, "P": 1024**2}


def period_range(period, today):
    """Return the first day and the day after the last one."""
    if period == "daily":
        return today - dt.timedelta(days=1), today
    if period == "weekly":
        return today - dt.timedelta(days=7), today
    end = today.replace(day=1)
    return (end - dt.timedelta(days=1)).replace(day=1), end


def seconds(text):
    """Convert [days-][hours:]minutes:seconds[.fraction]."""
    if not text:
        return 0.0
    days, _, clock = text.rpartition("-")
    total = 0.0
    for part in clock.split(":"):
        total = total * 60 + float(part)
    return total + int(days or 0) * 86400


def gigabytes(text):
    match = re.fullmatch(r"([\d.]+)([KMGTP]?)", text)
    return float(match[1]) * UNITS[match[2]] if match else 0.0


def tres(text, name):
    for item in text.split(","):
        key, _, value = item.partition("=")
        if key == name:
            return value
    return ""


def parse(sacct_output):
    """Return one dict per job. Peak memory is only recorded on the job steps."""
    jobs = {}
    for line in sacct_output.splitlines():
        row = dict(zip(FIELDS.split(","), line.split("|")))
        job_id, _, step = row["JobID"].partition(".")
        if step:
            if job_id in jobs:
                jobs[job_id]["rss"] = max(jobs[job_id]["rss"], gigabytes(row["MaxRSS"]))
            continue
        jobs[job_id] = {
            "id": job_id,
            "user": row["User"],
            "account": row["Account"],
            "partition": row["Partition"],
            "state": row["State"].split()[0],  # "CANCELLED by 1001"
            "hours": int(row["ElapsedRaw"] or 0) / 3600,
            "cpu_used": seconds(row["TotalCPU"]) / 3600,
            "cpus": int(row["AllocCPUS"] or 0),
            "gpus": int(tres(row["AllocTRES"], "gres/gpu") or 0),
            "mem": gigabytes(tres(row["AllocTRES"], "mem")),
            "rss": 0.0,
        }
    return list(jobs.values())


def table(header, rows):
    rows = [[str(cell) for cell in row] for row in [header, *rows]]
    widths = [max(map(len, column)) for column in zip(*rows)]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in rows)


def daily(jobs, _rates):
    parts = [f"{len(jobs)} jobs"]
    for key in ("state", "partition", "user"):
        counts = Counter(job[key] for job in jobs).most_common(10)
        parts.append(table([key.capitalize(), "Jobs"], counts))
    return "\n\n".join(parts)


def weekly(jobs, _rates):
    """Weighted by allocated CPU and memory time, so that long jobs count more."""
    users = defaultdict(lambda: [0, 0.0, 0.0, 0.0, 0.0])
    for job in jobs:
        for name in (job["user"], "(all)"):
            total = users[name]
            total[0] += 1
            total[1] += job["cpu_used"]
            total[2] += job["cpus"] * job["hours"]
            total[3] += job["rss"] * job["hours"]
            total[4] += job["mem"] * job["hours"]

    def percent(used, allocated):
        return f"{100 * used / allocated:.0f} %" if allocated else "-"

    rows = [
        [name, t[0], f"{t[2]:.1f}", percent(t[1], t[2]), percent(t[3], t[4])]
        for name, t in sorted(users.items(), key=lambda item: -item[1][2])
    ]
    note = "Memory is the largest single task, so jobs with many tasks look worse than they are."
    return table(["User", "Jobs", "CPU hours", "CPU used", "Memory used"], rows) + "\n\n" + note


def monthly(jobs, rates):
    accounts = defaultdict(lambda: [0.0, 0.0, 0.0])
    for job in jobs:
        total = accounts[job["account"]]
        total[0] += job["cpus"] * job["hours"]
        total[1] += job["gpus"] * job["hours"]
        total[2] += job["mem"] * job["hours"]
    prices = [float(rates[key]) for key in ("cpu_hour", "gpu_hour", "mem_gb_hour")]
    costs = {name: sum(a * p for a, p in zip(t, prices)) for name, t in accounts.items()}
    rows = [
        [name, *(f"{value:.1f}" for value in accounts[name]), f"{cost:.2f}"]
        for name, cost in sorted(costs.items(), key=lambda item: -item[1])
    ]
    rows.append(["Total", "", "", "", f"{sum(costs.values()):.2f}"])
    return table(["Account", "CPU hours", "GPU hours", "GB hours", f"Cost ({rates['currency']})"], rows)


def sacct(start, end, truncate):
    command = ["sacct", "-a", "-n", "-P", "-S", f"{start}", "-E", f"{end}", "-o", FIELDS]
    if truncate:  # only count the part of a job that is inside the period
        command.append("--truncate")
    return subprocess.run(command, stdout=subprocess.PIPE, check=True, universal_newlines=True).stdout


def send(config, subject, body):
    smtp = config["smtp"]
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = smtp["from"]
    message["To"] = config["report"]["recipient"]
    message.set_content(body)
    with smtplib.SMTP(smtp["server"], smtp.getint("port"), timeout=30) as server:
        if smtp.getboolean("starttls"):
            server.starttls()
        if smtp["username"]:
            server.login(smtp["username"], smtp["password"])
        server.send_message(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("period", choices=["daily", "weekly", "monthly"])
    parser.add_argument("--config", default="/etc/usage-report.ini")
    parser.add_argument("--print", action="store_true", help="print the report and do not save or mail it")
    args = parser.parse_args()

    config = configparser.ConfigParser(interpolation=None)
    with open(args.config, encoding="utf-8") as file:
        config.read_file(file)

    start, end = period_range(args.period, dt.date.today())
    last = end - dt.timedelta(days=1)
    title = f"Slurm {args.period} report {start}" + ("" if start == last else f" to {last}")
    jobs = parse(sacct(start, end, truncate=args.period == "monthly"))
    report = {"daily": daily, "weekly": weekly, "monthly": monthly}[args.period]
    body = title + "\n\n" + (report(jobs, config["rates"]) if jobs else "No jobs.") + "\n"

    if args.print:
        print(body)
        return
    path = Path(config["report"]["output_dir"]) / f"{args.period}-{start}.txt"
    path.write_text(body, encoding="utf-8")
    send(config, title, body)


if __name__ == "__main__":
    main()
