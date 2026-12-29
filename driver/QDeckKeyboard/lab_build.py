"""Run build.py, build a separate guard and run only user-space tests."""
import ctypes
import os
from pathlib import Path
from subprocess import run, CREATE_NO_WINDOW
import sys
import build as driver

here, out, tools = driver.here, driver.out, driver.tools
native = here.parents[1]/"native"
csc = Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
common = [csc, "/nologo", "/platform:x64", "/warnaserror+", "/optimize+",
          "/r:System.Windows.Forms.dll"]
sources = [native/"KeyboardPolicy.cs", native/"Keyboards.cs", native/"KeyboardFilter.cs",
          here/"LabSession.cs", here/"ExternalWatch.cs", here/"KeyboardUsage.cs"]
run([*common, "/target:winexe", "/define:QDECK_KMDF_LAB", "/out:QDeck.Keyboard.Lab.exe",
     *sources, native/"KeyboardGuard.cs", native/"KeyboardDiagnostics.cs", native/"F8Probe.cs", native/"F8Confirmation.cs", native/"KeyboardLease.cs"], cwd=out, check=True)
run([*common, "/out:LabTest.exe", *sources, here/"LabTest.cs"], cwd=out, check=True)
run([out/"LabTest.exe"], timeout=10, check=True, creationflags=CREATE_NO_WINDOW)
run([tools/"cl.exe", "/nologo", "/W4", "/WX", "/O2", "/Zl", "/LD", here/"policy_test.c", here/"input_test.c",
     "/link", "/noentry", "/nodefaultlib", "/out:PolicyTest.dll"], cwd=out, check=True)
tests = ctypes.CDLL(str(out/"PolicyTest.dll"))
for name, fn in (("policy_test.c", tests.RunTests), ("input_test.c", tests.RunInputTests)):
    line = fn()
    if line:
        sys.exit(f"Failed at {name}:{line}")
print("PASS: C# selection and heartbeat, C lease, 24 simulated hours and 4608 input matrix cases")

import guard_fault_test
run([*common, "/out:GuardFixture.exe", here/"GuardFixture.cs"], cwd=out, check=True)
guard_fault_test.run(tests, [str(out/"GuardFixture.exe")])
