import os
from pathlib import Path

from syntropy.agent import ClaudeAgent
from syntropy.app import SyntropyApp


def main():
    plugin_dir = os.environ.get("SYNTROPY_PLUGIN_DIR")
    SyntropyApp(ClaudeAgent(Path.cwd(), plugin_dir)).run()
