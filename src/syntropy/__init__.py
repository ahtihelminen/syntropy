import argparse
import os
import sys
from pathlib import Path

from syntropy.agent import ClaudeAgent
from syntropy.app import SyntropyApp


def read_arguments(arguments):
    parser = argparse.ArgumentParser(prog="syntropy")
    parser.add_argument("--new", action="store_true", help="start a fresh conversation")
    parser.add_argument("--no-intro", action="store_true", help="skip the start animation")
    return parser.parse_args(arguments)


def main():
    arguments = read_arguments(sys.argv[1:])
    plugin_dir = os.environ.get("SYNTROPY_PLUGIN_DIR")
    agent = ClaudeAgent(Path.cwd(), plugin_dir, arguments.new)
    SyntropyApp(agent, intro=not arguments.no_intro).run()
