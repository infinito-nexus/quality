import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Count the lines of a file.")
    parser.add_argument("path", help="file to count; run it from the repository root")
    args = parser.parse_args()
    try:
        with open(args.path, encoding="utf-8") as stream:
            print(sum(1 for _line in stream))
    except OSError:
        print("the file is not readable; check its path", file=sys.stderr)
        return 1
    return 0
