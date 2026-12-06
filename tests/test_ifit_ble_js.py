import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which('node'), reason='node is not installed')
def test_ifit_driver_against_a_simulated_treadmill():
    script = Path(__file__).parent / 'js' / 'ifit_ble_sim.js'
    out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
    assert 'IFIT_SIM_OK' in out.stdout, out.stdout + out.stderr
