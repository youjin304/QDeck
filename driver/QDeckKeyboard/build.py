"""Build an unsigned x64 lab binary. No installation, signing or service changes."""
import argparse
from pathlib import Path
from subprocess import run

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("--vc", type=Path, required=True)
parser.add_argument("--sdk", type=Path, required=True)
parser.add_argument("--wdk", type=Path, required=True)
parser.add_argument("--version", default="10.0.28000.0")
parser.add_argument("--out", type=Path, default=here / "build")
a = parser.parse_args()
out = a.out.resolve()
out.mkdir(parents=True, exist_ok=True)
tools = a.vc.resolve() / "bin/Hostx64/x64"
sdk = a.sdk.resolve() / "Include" / a.version
wdk = a.wdk.resolve()
inc = wdk / "Include" / a.version
includes = [inc/"km", inc/"shared", sdk/"shared", wdk/"Include/wdf/kmdf/1.31",
            a.vc.resolve()/"include", sdk/"ucrt"]
lib = wdk/"Lib"
run([tools/"cl.exe", "/nologo", "/c", "/kernel", "/W4", "/WX", "/GS", "/O2",
     "/guard:cf", "/Zl", "/D_AMD64_", "/DAMD64", "/D_WIN64",
     "/D_WIN32_WINNT=0x0A00", "/DNTDDI_VERSION=0x0A000008", "/DKMDF_VERSION_MAJOR=1",
     "/DKMDF_VERSION_MINOR=31", "/external:W0", *[f"/external:I{i}" for i in includes],
     here/"driver.c"], cwd=out, check=True)
run([tools/"link.exe", "/nologo", "/driver", "/subsystem:native", "/entry:FxDriverEntry",
     "/nodefaultlib", "/dynamicbase", "/nxcompat", "/guard:cf", "/integritycheck",
     "/machine:x64", "/opt:ref", "/opt:icf", "/out:QDeckKeyboard.sys",
     f"/libpath:{lib/a.version/'km/x64'}", f"/libpath:{lib/'wdf/kmdf/x64/1.31'}",
     "driver.obj", "WdfDriverEntry.lib", "WdfLdr.lib", "ntoskrnl.lib", "hal.lib",
     "BufferOverflowFastFailK.lib"], cwd=out, check=True)
