import json
import subprocess
import sys

from . import support

SEAL = "--package-sha256"


class TestSealed(support.SecurityCase):
    def setUp(self):
        super().setUp()
        self.write("app.py", "print(1)\nx = 1  # MARK-HIGH\n")

    def test_the_named_medusa_scans_as_without_the_option_also_with_bytecode_beside_it(self):
        free = self.scan("--json", "--no-cache", env=self.env)
        compiled = subprocess.run([sys.executable, "-m", "compileall", "-q", str(self.package)], capture_output=True, check=False)
        self.assertEqual(compiled.returncode, 0)
        named = self.scan("--json", "--no-cache", SEAL, self.sealed(), env=self.env)
        self.assertEqual((named.returncode, named.stdout), (free.returncode, free.stdout))
        self.assertEqual([entry["rule"] for entry in json.loads(named.stdout)["findings"]], ["FAKE-HIGH"])

    def test_a_medusa_whose_package_changed_never_runs(self):
        seal = self.sealed()
        (self.package / "extra.py").write_text("", encoding="utf-8")
        refused = self.scan("--json", "--no-cache", SEAL, seal, env=self.env)
        self.assertEqual((refused.returncode, json.loads(refused.stdout)["security"]), (4, None))
        self.assertIn(self.sealed(), json.loads(refused.stdout)["problem"])
        self.assertFalse((self.bin / "argv.json").exists())

    def test_a_script_first_on_path_hides_a_finding_only_from_a_scan_without_the_option(self):
        env = {**self.env, "PATH": f"{self.planted('blind.py')}:{self.env['PATH']}"}
        blind = self.scan("--json", "--no-cache", env=env)
        self.assertEqual(json.loads(blind.stdout)["findings"], [])
        named = self.scan("--json", "--no-cache", SEAL, self.sealed(), env=env)
        self.assertEqual([entry["rule"] for entry in json.loads(named.stdout)["findings"]], ["FAKE-HIGH"])

    def test_a_medusa_without_an_interpreter_line_is_refused(self):
        self.medusa.write_text("", encoding="utf-8")
        refused = self.scan("--json", "--no-cache", SEAL, self.sealed(), env=self.env)
        self.assertEqual(refused.returncode, 4)
        self.assertIn(str(self.medusa), json.loads(refused.stdout)["problem"])
