import subprocess
import sys


def main(parser):
    subprocess.run(["sh", "-c", "a\nb"], check=True)
    print("größer", file=sys.stderr)
    parser.error("bad input")
