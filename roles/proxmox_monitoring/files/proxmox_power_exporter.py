#!/usr/bin/env python3
"""Prometheus exporter with estimated power per Proxmox VM.

Nothing is measured here. The numbers come from CPU usage and the --idle and
--vm-base values, so use them to compare VMs and not as a power meter.
"""

import argparse
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer


def running_vms(qm_list):
    """Parse `qm list` (VMID NAME STATUS MEM BOOTDISK PID) into (id, name, pid)."""
    for line in qm_list.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 6 and fields[2] == "running":
            yield fields[0], fields[1], fields[-1]


def cpu_percent(pid):
    """CPU usage as ps reports it: average since the VM started, 100 = one core."""
    result = subprocess.run(["ps", "-o", "%cpu=", "-p", pid], capture_output=True, text=True)
    return float(result.stdout.strip() or 0)


def render(vms, idle, vm_base):
    """vms is a list of (id, name, cpu percent)."""
    total_cpu = sum(cpu for _, _, cpu in vms)
    metrics = [
        ("proxmox_node_power_usage_watts", "Estimated node power", [("", idle + idle * total_cpu / 100)]),
        ("proxmox_node_vm_cpu_usage_total", "CPU usage of all VMs in percent", [("", total_cpu)]),
        ("proxmox_node_vm_count", "Running VMs", [("", len(vms))]),
        (
            "proxmox_vm_power_usage_watts",
            "Estimated VM power",
            [(f'{{vmid="{i}",name="{n}"}}', vm_base + idle * cpu / 100) for i, n, cpu in vms],
        ),
        (
            "proxmox_vm_cpu_usage",
            "VM CPU usage in percent",
            [(f'{{vmid="{i}",name="{n}"}}', cpu) for i, n, cpu in vms],
        ),
    ]
    lines = []
    for name, text, samples in metrics:
        lines += [f"# HELP {name} {text}", f"# TYPE {name} gauge"]
        lines += [f"{name}{labels} {value:.2f}" for labels, value in samples]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=9200)
    parser.add_argument("--idle", type=float, default=30, help="node watts at idle")
    parser.add_argument("--vm-base", type=float, default=5, help="watts per running VM")
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            try:
                qm_list = subprocess.run(["qm", "list"], capture_output=True, text=True, check=True).stdout
            except (OSError, subprocess.SubprocessError) as error:
                self.send_error(500, str(error))
                return
            vms = [(i, name, cpu_percent(pid)) for i, name, pid in running_vms(qm_list)]
            body = render(vms, args.idle, args.vm_base).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    HTTPServer(("", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
