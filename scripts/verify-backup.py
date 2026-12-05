import argparse
from pathlib import Path

from personal_knowledge.backup import verify_backup
from personal_knowledge.cli import output

parser = argparse.ArgumentParser()
parser.add_argument("database", type=Path)
output(verify_backup(parser.parse_args().database))
