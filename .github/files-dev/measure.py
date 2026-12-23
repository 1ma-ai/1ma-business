"""Time and highest memory of the unit with the reader before and after. As root."""
import shutil, subprocess, sys
from pathlib import Path
folder, before = Path(sys.argv[1]), sys.argv[2]
sys.argv[1:] = [str(folder), "/tmp/out"]
sys.path[:0] = ["cloud/team/trial", "cloud/team/test"]
import run
for path in sorted(folder.glob("*.docx")):
    for turn in range(3):
        for name, program in (("before", before), ("after", "cloud/team/read.py")):
            shutil.copyfile(program, run.PROGRAM)
            data, about = run.ask("docx", path)
            print(path.name, name, len(data), "bytes", about, flush=True)
