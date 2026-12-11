"""Run unittest and expose failure details in Actions annotations, including on log-download failure."""
import os
import re
import subprocess
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
env = os.environ.copy()
env['PYTHONUTF8'] = '1'

result = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                        encoding='utf-8', errors='replace', env=env)
print(result.stdout, end='')
if result.returncode:
    blocks = re.findall(r'(?ms)^(?:FAIL|ERROR): .*?(?=^={20,}|\Z)', result.stdout)
    details = '\n'.join(blocks) or result.stdout[-5000:]
    escaped = details[-6000:].replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
    print(f'::error title=Unit tests failed::{escaped}')
sys.exit(result.returncode)
