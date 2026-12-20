"""Runs the command line entry point: python -m odekake."""

import sys

from odekake import cli

sys.exit(cli.main(sys.argv[1:]))
