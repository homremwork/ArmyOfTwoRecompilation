"""Synthetic paired capture summaries, no guest records."""
import subprocess
import sys
import tempfile
from pathlib import Path
import check


def trial(path, delta=0, label="synthetic", count=2):
    path.mkdir(exist_ok=True)
    (path / "capture-v1.toml").write_text(f'mode="play"\nlevel="synthetic"\nrun="{label}"\n')
    (path / "effective.toml").write_text((check.HERE / "shared.toml").read_text() +
                                        (check.HERE / "play.toml").read_text())
    (path / "status.toml").write_text(f'end="shutdown"\nfirst_flags=0\nsamples={count}\n')
    (path / "flight.csv").write_text("frame,discontinuity,sim_us,plus44,plus46,shared_rng,input_count\n"
                                     f"0,0,1,1,2,3,4\n1,0,2,1,{2 + delta},3,4\n")


with tempfile.TemporaryDirectory() as work:
    a, b = [Path(work) / name for name in ("left", "right")]
    trial(a)
    for expected, params in [(0, {}), (1, dict(delta=1)), (2, dict(label="other")), (2, dict(count=3))]:
        trial(b, **params)
        cmd = [sys.executable, "-B", check.HERE / "flight_pair.py", a, b]
        result = subprocess.run(cmd, capture_output=True, text=True)
        assert result.returncode == expected, result
        if expected == 1:
            assert "plus46 difference at frame 1" in result.stdout, result
print("Four synthetic flight pair cases passed")
