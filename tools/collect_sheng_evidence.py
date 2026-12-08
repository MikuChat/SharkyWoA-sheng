#!/usr/bin/env python3
"""Collect read-only Android evidence for a Xiaomi Pad 6S Pro (sheng).

Uses the Python standard library and an existing adb installation. It never
reboots, flashes, pushes files, changes partitions, or runs ``adb root``.
Raw firmware evidence can contain embedded boot metadata: keep the output
directory private and do not commit it to a public repository.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shlex
import struct
import subprocess
import sys
import tarfile


PROPERTY_KEYS = (
    "ro.product.device",
    "ro.product.vendor.device",
    "ro.product.model",
    "ro.product.manufacturer",
    "ro.build.id",
    "ro.build.display.id",
    "ro.build.fingerprint",
    "ro.build.version.release",
    "ro.build.version.sdk",
    "ro.build.version.incremental",
    "ro.build.version.security_patch",
    "ro.boot.slot_suffix",
)
PROPERTIES_SCRIPT = (
    "for key in " + " ".join(PROPERTY_KEYS)
    + "; do printf '%s=' \"$key\"; getprop \"$key\"; done"
)

# /sys/class/block/*/size and start are expressed in 512-byte sectors, even
# when queue/logical_block_size is 4096. SCSI candidates are recorded without
# assuming that every sd* device is the internal UFS (USB disks can be sd*).
BLOCK_SCRIPT = r'''found=0
for entry in /sys/class/block/sd*; do
    [ -e "$entry" ] || continue
    found=1
    name=${entry##*/}
    resolved=$(readlink -f "$entry") || exit 1
    sectors=$(cat "$entry/size") || exit 1
    logical_path="$entry/queue/logical_block_size"
    [ -r "$logical_path" ] || logical_path="${resolved%/*}/queue/logical_block_size"
    logical=$(cat "$logical_path") || exit 1
    start=-
    part=-
    if [ -e "$entry/start" ]; then start=$(cat "$entry/start") || exit 1; fi
    if [ -e "$entry/partition" ]; then part=$(cat "$entry/partition") || exit 1; fi
    printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$name" "$resolved" "$sectors" "$logical" "$start" "$part"
done
[ "$found" -eq 1 ] || { echo 'No readable SCSI block-device entries found.' >&2; exit 1; }
'''

LABELS_SCRIPT = r'''found=0
for directory in /dev/block/by-name /dev/block/bootdevice/by-name; do
    [ -d "$directory" ] || continue
    for entry in "$directory"/*; do
        [ -L "$entry" ] || continue
        target=$(readlink -f "$entry") || exit 1
        printf '%s\t%s\n' "${entry##*/}" "$target"
        found=1
    done
    [ "$found" -eq 0 ] || break
done
[ "$found" -eq 1 ] || { echo 'No readable partition-label symlinks found.' >&2; exit 1; }
'''

# Archive only memory-related DT nodes and root cell widths, never the whole
# expanded DT or /chosen/bootargs. No archive is extracted by this program.
DT_MEMORY_SCRIPT = r'''cd /sys/firmware/devicetree/base || exit 1
set -- '#address-cells' '#size-cells'
found=0
for node in memory memory@*; do
    [ -d "$node" ] || continue
    set -- "$@" "$node"
    found=1
done
[ "$found" -eq 1 ] || { echo 'No memory or memory@* DT node found.' >&2; exit 1; }
[ -d reserved-memory ] || { echo 'No reserved-memory DT node found.' >&2; exit 1; }
set -- "$@" reserved-memory
tar -cf - "$@"
'''

EVIDENCE = (
    ("meminfo", "meminfo.txt", "cat /proc/meminfo"),
    ("iomem", "iomem.txt", "cat /proc/iomem"),
    ("memblock_memory", "memblock_memory.txt", "cat /sys/kernel/debug/memblock/memory"),
    ("memblock_reserved", "memblock_reserved.txt", "cat /sys/kernel/debug/memblock/reserved"),
    ("partitions", "partitions.txt", "cat /proc/partitions"),
    ("scsi_block_layout", "scsi_block_layout.tsv", BLOCK_SCRIPT),
    ("partition_labels", "partition_labels.tsv", LABELS_SCRIPT),
    ("fdt", "fdt.dtb", "cat /sys/firmware/fdt"),
    ("dt_memory", "dt_memory.tar", DT_MEMORY_SCRIPT),
)
REMOTE_STATUS = re.compile(rb"\n__SHENG_EVIDENCE_EXIT__=(\d+)\n\Z")


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def parse_devices(data: bytes) -> list[tuple[str, str]]:
    devices = []
    for line in data.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith(("List of devices attached", "*")):
            continue
        fields = line.split(None, 1)
        if len(fields) == 2:
            devices.append((fields[0], fields[1].split()[0]))
    return devices


def validate_item(name: str, data: bytes) -> tuple[str, dict]:
    """Validate collection structure, not hardware compatibility or RAM health."""
    if not data:
        return "empty", {"detail": "The command succeeded but returned no data."}
    if name == "fdt":
        if len(data) < 40:
            return "invalid", {"detail": "FDT header is missing or truncated."}
        magic, total = struct.unpack_from(">II", data)
        if magic != 0xD00DFEED or total < 40 or total > len(data):
            return "invalid", {"detail": "FDT magic or total size is invalid.", "declared_size": total}
        return "ok", {
            "header_valid": True,
            "declared_size": total,
            "trailing_bytes": len(data) - total,
            "validation_scope": "Header and byte count only; memory layout is not validated.",
        }
    if name == "dt_memory":
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
                members = archive.getmembers()
            roots = {member.name.removeprefix("./").split("/", 1)[0] for member in members}
            allowed = all(root in {"#address-cells", "#size-cells", "reserved-memory", "memory"}
                          or root.startswith("memory@") for root in roots)
            if not allowed or "reserved-memory" not in roots or not any(
                root == "memory" or root.startswith("memory@") for root in roots
            ):
                return "invalid", {"detail": "Archive does not contain the expected memory-only DT nodes."}
            return "ok", {"archive_members": len(members), "extracted": False}
        except (tarfile.TarError, OSError, ValueError) as exc:
            return "invalid", {"detail": "Cannot parse the returned tar archive: " + str(exc)}
    text = data.decode("utf-8", errors="replace")
    if name == "meminfo":
        match = re.search(r"^MemTotal:\s+(\d+)\s+kB\s*$", text, re.MULTILINE)
        if not match:
            return "invalid", {"detail": "MemTotal is missing or not in the expected kB format."}
        kib = int(match.group(1))
        return "ok", {"mem_total_kib": kib, "mem_total_gib": round(kib / (1024 * 1024), 4)}
    if name == "iomem":
        ranges = re.findall(r"^\s*([0-9a-fA-F]+)-([0-9a-fA-F]+)\s*:", text, re.MULTILINE)
        if not ranges:
            return "invalid", {"detail": "No address ranges were returned."}
        if all(int(start, 16) == 0 and int(end, 16) == 0 for start, end in ranges):
            return "redacted", {"detail": "All addresses are zero; this is not a usable physical memory map."}
        return "ok", {"address_ranges": len(ranges)}
    if name == "scsi_block_layout":
        entries = []
        try:
            for line in text.splitlines():
                block, path, sectors, logical, start, partition = line.split("\t")
                numeric = [int(value) for value in (sectors, logical)]
                if any(value <= 0 for value in numeric):
                    raise ValueError("non-positive size or logical sector size")
                start_sector = None if start == "-" else int(start)
                partition_number = None if partition == "-" else int(partition)
                if start_sector is not None and start_sector < 0:
                    raise ValueError("negative start sector")
                entries.append({
                    "name": block,
                    "sysfs_path": path,
                    "ufs_path_match": "ufs" in path.lower(),
                    "size_sectors_512": numeric[0],
                    "size_bytes": numeric[0] * 512,
                    "logical_block_size": numeric[1],
                    "start_sector_512": start_sector,
                    "partition_number": partition_number,
                })
        except ValueError as exc:
            return "invalid", {"detail": "Malformed block-layout row: " + str(exc)}
        return "ok", {"entries": entries, "ufs_detection": "Path match only; inspect the recorded controller path."}
    return "ok", {}


class Collector:
    def __init__(self, args: argparse.Namespace, output: Path):
        self.args = args
        self.output = output
        self.serial = None
        self.summary = {
            "schema_version": 1,
            "started_at_utc": utc_now(),
            "collection_status": "in_progress",
            "expected_device": "sheng",
            "privileged_reads_requested": args.su,
            "adb_selector_recorded": False,
            "items": [],
            "assessment": {
                "ram_24gb_verified": False,
                "note": "This collects evidence only. MemTotal is Android usable RAM, not proof of full 24GB addressability, stability, or Windows compatibility.",
            },
            "sharing_note": "Keep this directory private. Raw firmware blobs can contain embedded boot metadata. Do not commit or upload it to a public repository.",
        }

    def redact(self, value: bytes) -> bytes:
        if self.serial:
            return value.replace(self.serial.encode("utf-8"), b"[device serial omitted]")
        return value

    def run(self, arguments: list[str]) -> tuple[int | None, bytes, bytes, str | None]:
        try:
            result = subprocess.run(
                [self.args.adb] + arguments, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=self.args.timeout, check=False,
            )
            return result.returncode, result.stdout, self.redact(result.stderr), None
        except subprocess.TimeoutExpired as exc:
            return None, exc.stdout or b"", self.redact(exc.stderr or b""), "timeout"
        except OSError as exc:
            return None, b"", b"", "Cannot execute adb: " + str(exc)

    def save_summary(self, status: str, error: str | None = None) -> None:
        self.summary["collection_status"] = status
        self.summary["finished_at_utc"] = utc_now()
        if error:
            self.summary["error"] = error
        (self.output / "summary.json").write_text(
            json.dumps(self.summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def select_device(self) -> None:
        code, stdout, _stderr, error = self.run(["devices"])
        if error or code != 0:
            raise RuntimeError(error or "adb devices failed; check adb installation and USB access.")
        devices = parse_devices(stdout)
        # Do not save adb devices output: it contains hardware serials or IPs.
        self.summary["adb_device_count"] = len(devices)
        if self.args.serial:
            matches = [device for device in devices if device[0] == self.args.serial]
            if len(matches) != 1:
                raise RuntimeError("The requested --serial does not uniquely match an attached adb device.")
        else:
            if not devices:
                raise RuntimeError("No adb device found. Connect the tablet and authorize USB debugging.")
            if len(devices) != 1:
                raise RuntimeError("Multiple adb devices found. Rerun with --serial to select the intended tablet explicitly.")
            matches = devices
        self.serial, state = matches[0]
        if state != "device":
            raise RuntimeError("Selected device is not ready for adb reads (state: " + state + ").")

    def collect(self, name: str, filename: str, script: str, privileged: bool) -> tuple[dict, bytes]:
        # Older adb exec-out transports do not propagate the remote exit code.
        # A fixed stdout footer reports it without creating a file on Android.
        # Run the read in a subshell so its `exit` cannot suppress the footer.
        framed_script = (
            "(\n" + script + "\n)\nstatus=$?\n"
            "printf '\\n__SHENG_EVIDENCE_EXIT__=%s\\n' \"$status\"\n"
        )
        command = ("su -c " if privileged else "sh -c ") + shlex.quote(framed_script)
        adb_code, stdout, stderr, error = self.run(["-s", self.serial, "exec-out", command])
        footer = REMOTE_STATUS.search(stdout)
        code = None
        if footer:
            code = int(footer.group(1))
            stdout = stdout[:footer.start()]
        elif not error:
            error = "No remote exit-status footer received; output is unvalidated (transport, shell, or su may have failed)."
        # Raw bytes are intentional: Windows text-mode newline conversion would
        # corrupt FDT and tar output. Failed/partial data are retained as evidence.
        (self.output / filename).write_bytes(stdout)
        stderr_file = filename + ".stderr.txt"
        (self.output / stderr_file).write_bytes(stderr)
        item = {
            "name": name, "file": filename, "stderr_file": stderr_file,
            "privileged": privileged, "exit_code": code, "adb_exit_code": adb_code,
            "bytes": len(stdout), "sha256": hashlib.sha256(stdout).hexdigest(),
        }
        if error:
            item.update(status="timeout" if error == "timeout" else "error", detail=error)
        elif code != 0 or adb_code != 0:
            item.update(status="failed", detail="Remote read failed; inspect the saved stderr. Any stdout is partial, unvalidated evidence.")
        else:
            status, metadata = validate_item(name, stdout)
            item.update(status=status, **metadata)
        self.summary["items"].append(item)
        self.save_summary("in_progress")
        print(name + ": " + item["status"])
        return item, stdout

    def execute(self) -> int:
        self.select_device()
        item, raw = self.collect("properties", "properties.txt", PROPERTIES_SCRIPT, privileged=False)
        if item["status"] != "ok":
            raise RuntimeError("Cannot read the device identity; collection stopped.")
        props = {}
        for line in raw.decode("utf-8", errors="replace").splitlines():
            key, separator, value = line.partition("=")
            if separator and key in PROPERTY_KEYS:
                props[key] = value.strip()
        self.summary["properties"] = props
        if props.get("ro.product.device") != "sheng":
            raise RuntimeError("ro.product.device is not exactly sheng; collection stopped to avoid using evidence from another device.")
        vendor = props.get("ro.product.vendor.device", "")
        if vendor and vendor != "sheng":
            raise RuntimeError("The vendor device identity conflicts with sheng; collection stopped.")
        self.summary["device_identity_checked"] = True
        for name, filename, script in EVIDENCE:
            self.collect(name, filename, script, privileged=self.args.su)
        incomplete = any(item["status"] != "ok" for item in self.summary["items"])
        self.save_summary("partial" if incomplete else "complete")
        return 1 if incomplete else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collect read-only sheng RAM/UFS evidence using adb. No reboot, flash, device writes, or adb root.",
        epilog="Exit codes: 0 = collection complete, 1 = incomplete evidence, 2 = preflight/identity error. None means 24GB support is verified. Keep output private; never commit it publicly.",
    )
    parser.add_argument("--adb", default="adb", help="Path to adb or adb.exe (default: adb on PATH).")
    parser.add_argument("--serial", help="Exact adb device selector; required when more than one device is attached. Not recorded in evidence.")
    parser.add_argument("--su", action="store_true", help="Use existing su -c for evidence reads. Does not install root or run adb root; may require an on-device root grant.")
    parser.add_argument("--output", type=Path, help="New local output directory; must not already exist. Default: repository out/sheng-evidence-UTC_TIMESTAMP (gitignored).")
    parser.add_argument("--timeout", type=float, default=30.0, help="Per-command timeout in seconds (default: 30).")
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be positive and finite")
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = args.output or Path(__file__).resolve().parents[1] / "out" / ("sheng-evidence-" + timestamp)
    output = output.expanduser().resolve()
    try:
        output.mkdir(mode=0o700, parents=True, exist_ok=False)
    except OSError as exc:
        print("Cannot create a new output directory: " + str(exc), file=sys.stderr)
        return 2
    collector = Collector(args, output)
    try:
        result = collector.execute()
    except (RuntimeError, OSError) as exc:
        collector.save_summary("blocked", str(exc))
        print("Stopped: " + str(exc), file=sys.stderr)
        result = 2
    except KeyboardInterrupt:
        collector.save_summary("interrupted", "Interrupted by the user; evidence may be incomplete.")
        print("Interrupted; collected evidence was retained.", file=sys.stderr)
        result = 130
    print("Evidence directory: " + str(output))
    print("Keep this directory private; do not commit it to a public repository.")
    print("Collection does not verify full 24GB usability or Windows compatibility.")
    return result


if __name__ == "__main__":
    sys.exit(main())
