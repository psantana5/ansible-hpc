"""Tests for the scripts in roles/*/files. Run: python3 -m unittest discover tests"""

import datetime as dt
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROLES = Path(__file__).parent.parent / "roles"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


report = load(ROLES / "reporting/files/usage_report.py")
power = load(ROLES / "slurm_power_monitoring/files/power_metrics.py")
proxmox = load(ROLES / "proxmox_monitoring/files/proxmox_power_exporter.py")

SACCT = """\
10|ana|cfes|highmem|COMPLETED|3600|02:00:00|4|billing=4,cpu=4,mem=8G,node=1|
10.batch||cfes||COMPLETED|3600|02:00:00|4|cpu=4,mem=8G,node=1|4194304K
11|bo|astro|highcpu|CANCELLED by 1001|1800|10:00.500|2|cpu=2,gres/gpu=1,mem=512M,node=1|
12|bo|astro|highcpu|PENDING|0|00:00:00|0||
"""
RATES = {"currency": "€", "cpu_hour": "0.05", "gpu_hour": "0.50", "mem_gb_hour": "0.01"}


class UsageReport(unittest.TestCase):
    def setUp(self):
        self.jobs = report.parse(SACCT)

    def test_periods(self):
        day = dt.date(2027, 1, 1)
        self.assertEqual(report.period_range("daily", day), (dt.date(2026, 12, 31), day))
        self.assertEqual(report.period_range("weekly", day), (dt.date(2026, 12, 25), day))
        self.assertEqual(report.period_range("monthly", day), (dt.date(2026, 12, 1), day))

    def test_times(self):
        self.assertEqual(report.seconds("1-02:03:04"), 93784)
        self.assertEqual(report.seconds("10:00.500"), 600.5)
        self.assertEqual(report.seconds(""), 0)

    def test_steps_are_merged_into_their_job(self):
        self.assertEqual([job["id"] for job in self.jobs], ["10", "11", "12"])
        self.assertEqual(self.jobs[0]["rss"], 4)
        self.assertEqual(self.jobs[1]["state"], "CANCELLED")
        self.assertEqual((self.jobs[1]["gpus"], self.jobs[1]["mem"]), (1, 0.5))

    def test_weekly_efficiency(self):
        line = next(row for row in report.weekly(self.jobs, RATES).splitlines() if row.startswith("ana"))
        self.assertEqual(line.split(), ["ana", "1", "4.0", "50", "%", "50", "%"])

    def test_monthly_cost(self):
        text = report.monthly(self.jobs, RATES)
        # cfes: 4 CPU h * 0.05 + 8 GB h * 0.01. astro: 1 * 0.05 + 0.5 * 0.50 + 0.25 * 0.01
        self.assertRegex(text, r"astro .* 0\.30\n")
        self.assertRegex(text, r"cfes .* 0\.28\n")
        self.assertRegex(text, r"Total +0\.58$")

    def test_daily_counts(self):
        self.assertIn("CANCELLED  1", report.daily(self.jobs, RATES))


class PowerMetrics(unittest.TestCase):
    def test_counter_wraparound(self):
        watts = power.rapl_watts({"p": (900, 1000)}, {"p": (100, 1000)}, 2)
        self.assertAlmostEqual(watts, 200 / 1e6 / 2)

    def test_only_packages_are_read(self):
        with tempfile.TemporaryDirectory() as root:
            for zone, name in [("intel-rapl:0", "package-0"), ("intel-rapl:0:0", "core"), ("intel-rapl:1", "psys")]:
                path = Path(root, zone)
                path.mkdir()
                (path / "name").write_text(name + "\n")
                (path / "energy_uj").write_text("5\n")
                (path / "max_energy_range_uj").write_text("10\n")
            self.assertEqual(power.read_rapl(Path(root)), {"intel-rapl:0": (5, 10)})

    def test_job_share_is_per_node(self):
        self.assertEqual(list(power.job_shares("7|ana|8|2\n", 16)), [("7", "ana", 0.25)])

    def test_output(self):
        text = power.render("nodo01", 40, "rapl", 10, 0, [("7", "ana", 0.5)])
        self.assertIn('node_power_usage_watts{hostname="nodo01"} 50.00\n', text)
        self.assertIn('slurm_job_power_watts{hostname="nodo01",job_id="7",user="ana"} 25.00\n', text)


class ProxmoxExporter(unittest.TestCase):
    def test_running_vms(self):
        text = (
            "      VMID NAME                 STATUS     MEM(MB)    BOOTDISK(GB) PID\n"
            "       100 slurm01              running    4096              32.00 1234\n"
            "       101 old                  stopped    2048              32.00 0\n"
        )
        self.assertEqual(list(proxmox.running_vms(text)), [("100", "slurm01", "1234")])

    def test_output(self):
        text = proxmox.render([("100", "slurm01", 50.0)], 30, 5)
        self.assertIn("proxmox_node_power_usage_watts 45.00\n", text)
        self.assertIn('proxmox_vm_power_usage_watts{vmid="100",name="slurm01"} 20.00\n', text)


if __name__ == "__main__":
    unittest.main()
