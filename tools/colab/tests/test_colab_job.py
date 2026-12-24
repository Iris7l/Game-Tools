"""Fault tests for colab_job.py without Colab:  python3 -m unittest discover -s tools/colab/tests"""
import json, os, pathlib, signal, subprocess, sys, tempfile, time, unittest
HERE = pathlib.Path(__file__).resolve().parent
JOB = HERE.parent / "colab_job.py"


class T(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.d = pathlib.Path(t.name)
        os.chmod(HERE / "fake_colab.py", 0o755)
        (self.d / "a b$x.txt").write_text("input")
        self.env = {**os.environ, "COLAB_BIN": str(HERE / "fake_colab.py"), "FAKE_DIR": t.name,
                    "COLAB_JOBS_STATE": f"{t.name}/state", "COLAB_JOB_REMOTE": f"{t.name}/vm"}

    def args(self, cmd, *more):
        return [sys.executable, str(JOB), "run", "t1", "--recipe", "smoke", "--cmd", cmd, "--poll", "0.2",
                "--sync-every", "0.5", "--dest", str(self.d / "got"), "--upload", str(self.d / "a b$x.txt"), *more]

    def run_job(self, cmd, *more, **env):
        return subprocess.run(self.args(cmd, *more), env={**self.env, **env}, capture_output=True, text=True, timeout=100)

    def vms(self):
        f = self.d / "vms.json"
        return json.loads(f.read_text()) if f.exists() else {}

    def got(self, n):
        return (self.d / "got" / n).read_text().strip()

    def calls(self, word):
        return [c for c in (self.d / "calls.log").read_text().splitlines() if c.startswith(word)]

    def test_success_with_odd_names(self):
        r = self.run_job('mkdir -p $OUT/sub; cp "a b\\$x.txt" "$OUT/sub/r {1} \\$y.txt"; echo hello')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.got("sub/r {1} $y.txt"), "input")
        self.assertIn("hello", self.got("job.log"))
        self.assertIn("--gpu T4", self.calls("new")[0])
        self.assertEqual(self.vms(), {})

    def test_job_error_saves_then_releases(self):
        r = self.run_job("echo part > $OUT/p.txt; exit 7")
        self.assertEqual(r.returncode, 7, r.stdout)
        self.assertEqual(self.got("p.txt"), "part")
        self.assertEqual(self.vms(), {})

    def test_sigterm_saves_then_releases(self):
        p = subprocess.Popen(self.args("echo half > $OUT/h.txt; echo started; sleep 60"), env=self.env,
                             stdout=subprocess.PIPE, text=True)
        for line in p.stdout:
            if line.startswith("started"):
                break
        p.send_signal(signal.SIGTERM)
        out = p.stdout.read()
        self.assertEqual(p.wait(60), 130, out)
        self.assertEqual(self.got("h.txt"), "half")
        self.assertEqual(self.vms(), {})
        p.stdout.close()

    def test_kill_then_rescue(self):
        p = subprocess.Popen(self.args("echo keep > $OUT/k.txt; echo started; sleep 30", "--sync-every", "999"),
                             env=self.env, stdout=subprocess.PIPE, text=True)
        for line in p.stdout:
            if line.startswith("started"):
                break
        p.kill()
        p.wait()
        p.stdout.close()
        self.assertEqual(len(self.vms()), 1)
        r = subprocess.run([sys.executable, str(JOB), "rescue", "t1"], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.got("k.txt"), "keep")
        self.assertEqual(self.vms(), {})

    def test_watchdog_releases_an_abandoned_vm(self):
        # Stands in for the module that exists on Colab machines.
        (self.d / "google/colab").mkdir(parents=True)
        (self.d / "google/colab/__init__.py").touch()
        (self.d / "google/colab/runtime.py").write_text(
            f"def unassign(): open({str(self.d / 'vms.json')!r}, 'w').write('{{}}')")
        p = subprocess.Popen(self.args("echo started", "--poll", "60"), stdout=subprocess.PIPE, text=True,
                             env={**self.env, "PYTHONPATH": str(self.d), "COLAB_JOB_GRACE": "2"})
        for line in p.stdout:
            if line.startswith("started"):
                break
        p.kill()
        p.wait()
        p.stdout.close()
        end = time.time() + 20
        while self.vms() and time.time() < end:
            time.sleep(0.5)
        self.assertEqual(self.vms(), {})

    def test_falls_back_to_next_cheapest_but_not_premium(self):
        r = self.run_job("true", FAKE_NO_GPU="T4")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual([c.split()[-1] for c in self.calls("new")], ["T4", "L4"])
        r = self.run_job("true", FAKE_NO_GPU="T4,L4")
        self.assertEqual(r.returncode, 1)
        self.assertFalse(any("A100" in c for c in self.calls("new")))

    def test_ghost_vm_from_failed_request_is_released(self):
        r = self.run_job("true", FAKE_GHOST="1")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("left over", r.stdout)
        self.assertEqual(self.vms(), {})

    def test_corrupt_download_and_failed_stop_are_retried(self):
        r = self.run_job("echo ok > $OUT/o.txt", FAKE_CORRUPT="1", FAKE_STOP_FAIL="2")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.got("o.txt"), "ok")
        self.assertEqual(self.vms(), {})

    def test_unreachable_vm_is_released(self):
        r = self.run_job("true", FAKE_DEAD_ON="nvidia-smi")
        self.assertEqual(r.returncode, 1)
        self.assertIn("colab.dev", r.stdout)
        self.assertEqual(self.vms(), {})

    def test_time_limit(self):
        r = self.run_job("echo t > $OUT/t.txt; sleep 60", "--max-minutes", "0.05")
        self.assertEqual(r.returncode, 124, r.stdout)
        self.assertEqual(self.got("t.txt"), "t")
        self.assertEqual(self.vms(), {})

    def test_budget_is_checked_before_any_vm(self):
        self.assertEqual(self.run_job("true", FAKE_BALANCE="5.10").returncode, 1)
        self.assertEqual(self.run_job("true", "--max-minutes", "300").returncode, 1)
        self.assertEqual(self.run_job("true", "--gpu", "A100").returncode, 1)
        self.assertEqual(self.calls("new"), [])


if __name__ == "__main__":
    unittest.main()
