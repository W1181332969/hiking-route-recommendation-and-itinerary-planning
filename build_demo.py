"""Build both offline entry points from the same page template and modules."""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--export', type=Path, help='also save a standalone copy at this path')
args = parser.parse_args()


def read(filename):
    return (ROOT / filename).read_text(encoding='utf-8')


parts = []
for filename in ('routes.mjs', 'planner.mjs', 'forecast.mjs', 'app.mjs'):
    source = re.sub(r'^import .*;\n', '', read(filename), flags=re.MULTILINE)
    source = re.sub(r'^export (?=(const|(?:async )?function) )', '', source, flags=re.MULTILINE)
    parts.append(source)
script = '\n'.join(parts).replace('</script', '<\\/script')
html = read('index.template.html').replace('<link rel="stylesheet" href="styles.css">', f'<style>{read("styles.css")}</style>')
html = html.replace('<script type="module" src="app.mjs"></script>', f'<script>\n(() => {{\n"use strict";\n{script}\n}})();\n</script>')
entries = [ROOT / 'index.html']
if args.export:
    entries.append(args.export)
for entry in entries:
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(html, encoding='utf-8')
    print(entry)
