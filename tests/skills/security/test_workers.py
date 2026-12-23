import os
import signal
import subprocess
import sys
from types import SimpleNamespace
from unittest import TestCase, mock

from . import support


class TestScanWorkers(TestCase):
    def test_medusa_takes_95_percent_of_the_physical_cores_and_leaves_one_free(self):
        launch = support.launch()
        for cores, workers in ((1, 1), (2, 1), (4, 3), (14, 13), (20, 19), (40, 38), (100, 95)):
            with self.subTest(cores=cores):
                self.assertEqual(launch.scan_workers(cores, 0.0), workers)

    def test_medusa_takes_only_the_cores_other_work_leaves_free(self):
        launch = support.launch()
        for cores, busy, workers in ((20, 0.5, 9), (20, 0.9, 1), (20, 1.0, 1), (40, 0.25, 28), (16, 0.75, 3)):
            with self.subTest(cores=cores, busy=busy):
                self.assertEqual(launch.scan_workers(cores, busy), workers)

    def test_busy_share_reads_the_aggregate_cpu_line(self):
        launch = support.launch()
        before = "cpu  100 0 100 700 100 0 0 0 50 0\ncpu0 1 2 3 4\n"
        after = "cpu  250 0 250 900 100 0 0 0 90 0\ncpu0 1 2 3 4\n"
        self.assertAlmostEqual(launch.busy_share(before, after), 0.6)
        self.assertEqual(launch.busy_share(after, after), 0.0)
        self.assertEqual(launch.busy_share(after, before), 0.0)

    def test_physical_cores_count_core_ids_per_socket_and_skip_hyperthreads(self):
        launch = support.launch()
        block = "processor\t: {n}\nphysical id\t: {socket}\ncore id\t\t: {core}\n\n"
        cpuinfo = "".join(block.format(n=n, socket=n // 4, core=n % 2) for n in range(8))
        self.assertEqual(launch.physical_cores(cpuinfo), 4)
        self.assertEqual(launch.physical_cores(""), os.cpu_count())

    def test_a_pinned_scan_takes_at_most_the_cores_it_was_granted(self):
        launch = support.launch()
        with mock.patch.object(launch, "physical_cores", return_value=20), mock.patch.object(launch, "host_busy", return_value=0.0):
            for granted, workers in ((1, 1), (3, 3), (40, 19)):
                with self.subTest(granted=granted), mock.patch.object(launch.os, "sched_getaffinity", return_value=set(range(granted))):
                    self.assertEqual(launch.host_workers(), workers)
            with mock.patch.object(launch, "os", SimpleNamespace()):
                self.assertEqual(launch.host_workers(), 19)

    def test_the_first_stop_signal_ignores_the_others_and_kills_the_group(self):
        launch = support.launch()
        for number in launch.STOPS:
            self.addCleanup(signal.signal, number, signal.signal(number, signal.default_int_handler))
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        self.addCleanup(support.ended, [sleeper.pid])
        launch.halt([sleeper.pid], launch.STOPS)
        self.assertEqual([signal.getsignal(number) for number in launch.STOPS], [signal.SIG_IGN] * len(launch.STOPS))
        self.assertEqual(sleeper.wait(timeout=10), -signal.SIGKILL)
