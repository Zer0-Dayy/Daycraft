"""Reject bundles that would require Rosetta or a newer OS at launch."""

from pathlib import Path
import sys

from macholib.MachO import MachO
from macholib.mach_o import LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX

count = 0
for path in Path(sys.argv[1]).rglob("*"):
    if path.is_symlink() or not path.is_file():
        continue
    with path.open("rb") as stream:
        if stream.read(4) not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            continue
    count += 1
    arm = [h for h in MachO(str(path)).headers if h.header.cputype == 0x0100000C]
    if not arm:
        raise SystemExit(f"Missing arm64 slice in {path}")
    for header in arm:
        for load, info, _ in header.commands:
            if load.cmd in (LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX):
                minimum = info.minos if load.cmd == LC_BUILD_VERSION else info.version
                if minimum > (14 << 16):
                    raise SystemExit(f"{path} requires macOS {minimum >> 16}.{(minimum >> 8) & 255}")
assert count
print(f"Checked architecture and OS deployment targets in {count} Mach-O files.")
