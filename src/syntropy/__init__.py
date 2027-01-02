import argparse
import os
import sys
from functools import partial
from pathlib import Path

from syntropy.agent import ClaudeAgent
from syntropy.app import SyntropyApp
from syntropy.watch import Watch


def read_arguments(arguments):
    parser = argparse.ArgumentParser(prog="syntropy")
    parser.add_argument("--new", action="store_true", help="start a fresh conversation")
    return parser.parse_args(arguments)


def main():
    arguments = read_arguments(sys.argv[1:])
    plugin_dir = os.environ.get("SYNTROPY_PLUGIN_DIR")
    agent = ClaudeAgent(Path.cwd(), plugin_dir, arguments.new, operator=True)
    new_agent = partial(ClaudeAgent, Path.cwd(), plugin_dir, arguments.new, written=set())
    app = SyntropyApp(agent, belt=Watch(), new_agent=new_agent, reopen_tabs=not arguments.new)
    app.run()
