"""Exercise AFP from the same console-free entry used by owner UAT."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_afp_worker import PYTHON, ROOT, synthetic


@pytest.mark.skipif(os.name != 'nt' or not PYTHON.exists(), reason='Windows AFP runtime required')
def test_windowed_parent_can_open_preview_and_media(tmp_path):
    source = tmp_path / 'synthetic.afp'
    source.write_bytes(synthetic())
    result = tmp_path / 'result.json'
    script = tmp_path / 'scenario.py'
    script.write_text('''
import json, sys, time
from pathlib import Path
from PyQt6.QtCore import QCoreApplication, QTimer
from afp.supervisor import Supervisor
app = QCoreApplication([])
root = Path(sys.argv[1])
supervisor = Supervisor(root / 'sessions')
session = supervisor.open(root / 'synthetic.afp')
data = {'preview': False, 'media': False}
pending = [('render', {'page_index0': 0, 'dpi': 96}), ('preflight', {'limit': 100})]
def received(operation, payload):
    if operation == 'render': data['preview'] = payload.get('width', 0) > 0
    if operation == 'preflight': data['media'] = bool(payload.get('pages'))
    if pending:
        operation, payload = pending.pop(0)
        session.request(operation, payload)
    else:
        data['state'] = 'ready'
        session.close()
session.result.connect(received)
deadline = time.monotonic() + 12
def tick():
    if session.state == 'failed' and not data.get('state'):
        data.update(state='failed', error=session.error)
        session.close()
    if time.monotonic() > deadline and not data.get('state'):
        data['state'] = 'timeout'
        session.close()
    if not supervisor.sessions:
        (root / 'result.json').write_text(json.dumps(data))
        app.quit()
timer = QTimer()
timer.timeout.connect(tick)
timer.start(10)
app.exec()
''', encoding='utf-8')
    environment = {**os.environ, 'PYTHONPATH': str(ROOT)}
    # The runner enables faulthandler on its console process. pythonw has no stderr.
    environment.pop('PYTHONFAULTHANDLER', None)
    pythonw = Path(sys.executable).with_name('pythonw.exe')
    assert pythonw.is_file(), f'Windowed interpreter is missing: {pythonw}'
    subprocess.run([str(pythonw), str(script), str(tmp_path)],
                   cwd=ROOT, env=environment, timeout=20, check=True)
    data = json.loads(result.read_text())
    assert data['state'] == 'ready', data
    assert data['preview'] and data['media'], data
