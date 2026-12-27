#!/usr/bin/env python3
"""Write node and Slurm job power to node_exporter's textfile collector.

CPU power is read from RAPL when the kernel exposes it. Without RAPL (most
virtual machines) it is a guess based on load, and memory power is always a
guess based on usage. The source label tells measured and estimated apart.
"""

import os
import subprocess
import time
from pathlib import Path

OUTPUT = Path(os.environ.get("POWER_METRICS_OUTPUT",
                           "/var/lib/node_exporter/textfile_collector/power_metrics.prom"))
RAPL = Path("/sys/class/powercap")
INTERVAL = 60
SAMPLE_SECONDS = 1

# Watts at idle and extra watts at full load, used when nothing is measured.
CPU_IDLE, CPU_MAX_EXTRA = 10, 90
MEM_IDLE, MEM_MAX_EXTRA = 5, 15


def read_rapl(root=RAPL):
    """Return {package: (energy in uJ, counter range in uJ)}."""
    readings = {}
    # intel-rapl:0 is a package. intel-rapl:0:0 is a part of it.
    for zone in root.glob("intel-rapl:*"):
        if zone.name.count(":") == 1 and (zone / "name").read_text().startswith("package"):
            readings[zone.name] = (
                int((zone / "energy_uj").read_text()),
                int((zone / "max_energy_range_uj").read_text()),
            )
    return readings


def rapl_watts(before, after, seconds):
    joules = 0
    for package, (start, limit) in before.items():
        end = after[package][0]
        if end < start:  # the counter wrapped around
            end += limit
        joules += (end - start) / 1e6
    return joules / seconds


def cpu_power():
    try:
        before = read_rapl()
        if before:
            start = time.monotonic()
            time.sleep(SAMPLE_SECONDS)
            after = read_rapl()
            return rapl_watts(before, after, time.monotonic() - start), "rapl"
    except OSError:
        pass
    load = min(1.0, os.getloadavg()[0] / os.cpu_count())
    return CPU_IDLE + CPU_MAX_EXTRA * load, "estimate"


def memory_power(meminfo):
    values = {}
    for line in meminfo.splitlines():
        key, _, rest = line.partition(":")
        values[key] = int(rest.split()[0])
    used = 1 - values["MemAvailable"] / values["MemTotal"]
    return MEM_IDLE + MEM_MAX_EXTRA * used


def run(*command):
    try:
        return subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            check=True,
            timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def gpu_power():
    out = run("nvidia-smi", "--query-gpu=power.draw", "--format=csv,noheader,nounits")
    watts = 0.0
    for line in out.splitlines():
        try:
            watts += float(line)
        except ValueError:  # "[N/A]" on cards without a sensor
            pass
    return watts


def job_shares(squeue_output, cpus):
    """Yield (job id, user, share of this node's CPUs)."""
    for line in squeue_output.splitlines():
        job_id, user, job_cpus, nodes = line.split("|")
        yield job_id, user, min(1.0, int(job_cpus) / int(nodes) / cpus)


def render(host, cpu, cpu_source, memory, gpu, jobs):
    total = cpu + memory + gpu
    lines = []

    def gauge(name, text, samples):
        lines.append(f"# HELP {name} {text}")
        lines.append(f"# TYPE {name} gauge")
        lines.extend(f"{name}{{{labels}}} {value:.2f}" for labels, value in samples)

    node = f'hostname="{host}"'
    gauge("node_power_usage_watts", "CPU, memory and GPU power", [(node, total)])
    gauge("node_cpu_power_watts", "CPU power", [(f'{node},source="{cpu_source}"', cpu)])
    gauge("node_memory_power_watts", "Estimated memory power", [(node, memory)])
    gauge("node_gpu_power_watts", "GPU power from nvidia-smi", [(node, gpu)])
    if jobs:
        gauge(
            "slurm_job_power_watts",
            "Node power divided by allocated CPUs",
            [(f'{node},job_id="{j}",user="{u}"', total * share) for j, u, share in jobs],
        )
    return "\n".join(lines) + "\n"


def collect():
    host = os.uname().nodename.split(".")[0]
    cpu, source = cpu_power()
    memory = memory_power(Path("/proc/meminfo").read_text())
    squeue = run("squeue", "-h", "-t", "R", "-w", host, "-o", "%i|%u|%C|%D")
    return render(host, cpu, source, memory, gpu_power(), list(job_shares(squeue, os.cpu_count())))


def main():
    while True:
        # Rename so that node_exporter never reads a half-written file.
        temporary = OUTPUT.with_suffix(".tmp")
        temporary.write_text(collect())
        temporary.replace(OUTPUT)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
