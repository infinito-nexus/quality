from tests.integration.support import findings_of_rule

RULE = "test.presence-assertion"
PATH = "tests/test_page.py"
MODULE = (
    "import subprocess\n"
    "import unittest\n"
    "from pathlib import Path\n"
    "\n"
    "\n"
    "class PageTest(unittest.TestCase):\n"
    "    def test_mixed(self):\n"
    "        done = subprocess.run(['true'], capture_output=True, text=True)\n"
    "        self.assertEqual(done.returncode, 0)\n"
    "        self.assertIn('held', Path('page.js').read_text())\n"
    "\n"
    "    def test_guard(self):\n"
    "        source = Path('page.js').read_text()\n"
    "        self.assertIn('held', source)\n"
    "        broken = source.replace('held', 'free')\n"
    "        subprocess.run(['true', broken], check=True)\n"
    "\n"
    "    def test_run_output(self):\n"
    "        done = subprocess.run(['echo', 'ok'], capture_output=True, text=True)\n"
    "        self.assertIn('ok', done.stdout)\n"
    "\n"
    "    def test_absence(self):\n"
    "        subprocess.run(['true'], check=True)\n"
    "        self.assertNotIn('python -c', Path('Makefile').read_text())\n"
)


def test_only_the_presence_line_of_the_mixed_test_is_reported(target):
    target.write("page.js", "held\n")
    target.write("Makefile", "all:\n")
    target.write(PATH, MODULE)
    target.commit()
    result = target.check("--all", "--json", "--rule", RULE)
    assert findings_of_rule(result, RULE) == [(PATH, 10)]
