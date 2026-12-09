# Experimental sheng 24GB UEFI patch

This patch is source preparation for a modified sheng, not a validated 24GB firmware release.

## Baseline

- Upstream: `https://github.com/SharkyWoA/UEFI-sheng`
- Exact commit: `085ece56481153e77a8d3d12c962f190005a3061` (SharkyWoA-sheng v1.5.3)
- Patch: `0001-sheng-24gb-conservative-probe.patch`
- Patch SHA-256: `a9cb73019d66739e6930885aebe8c6caa27a2c23363153d5021b81e901e5d641`

The main repository keeps the upstream submodule commit. The experiment is an explicit patch so an ordinary checkout does not silently turn a release firmware into an experimental one.

## Apply and run host checks

From the main repository root, with a clean UEFI submodule:

```bash
git submodule update --init uefi/UEFI-sheng
git -C uefi/UEFI-sheng rev-parse HEAD
git -C uefi/UEFI-sheng apply --check ../../patches/0001-sheng-24gb-conservative-probe.patch
git -C uefi/UEFI-sheng apply ../../patches/0001-sheng-24gb-conservative-probe.patch
python3 uefi/UEFI-sheng/tests/test_memory_probe_host.py
python3 uefi/UEFI-sheng/tests/test_probe_boot_policy.py
```

Verify the reported HEAD equals the exact baseline above before applying. `apply --check` validates context; it is not a hardware test. Running the apply command twice is an error, not a reason to force it.

The tests require a Linux host and a C compiler. The memory harness compiles the actual policy C source with synthetic FDT/SMEM data and UBSan. The menu harness compiles the real menu function against protocol stubs. They do not access a tablet.

## Build switch and outputs

The upstream `scripts/build_local.sh` expects an already prepared `winuefi-builder` environment: the patched Sharky overlay is mounted at `/winuefi`, and its compatible Mu-Silicium/UniXNU build tree and dependencies are at `/work`. This repository does not claim that such a container already exists on the user's computer.

In that prepared environment:

```bash
docker exec -e SHENG_24GB_CONSERVATIVE_PROBE=1 winuefi-builder bash /winuefi/scripts/build_local.sh
```

Expected output directory is `out_probe_24gb/` under the overlay, containing:

- `UEFI-sheng-24gb-probe.img`
- `SILICIUM_UEFI_24GB_PROBE.fd`
- `BootShim.Dualboot.bin`

The switch is mutually exclusive with `SHENG_12GB_MEMORY_MAP=1`. It builds only the daily probe path, with a distinct output location; it does not create the automatic fastboot-test/BCB variant. The upstream ordinary GitHub workflow still builds its normal variants: applying this patch alone does not make that workflow generate a 24GB artifact.

A complete AARCH64 firmware cross-build was **not** performed in this session. The upstream overlay currently clones the base `sheng` branch without a fixed revision. A real build must record and review the exact base commit and recursive submodule revisions; the host test adaptation records its reference source in its header and license file.

## Default probe policy

- Accept only the live FDT path by default.
- Require FDT `ddr_size=24` and non-overlapping banks totaling 23–24GiB. Some memory node descriptions already omit holes; the sum is a consistency gate, not a substitute for device evidence.
- Derive all free intervals and their upper bounds from that live table.
- Keep the whole `0x880000000..0x8C0000000` high-bank low window unavailable, instead of guessing the 24GB variant's moving hard hole.
- Keep static firmware reservations and FDT reservations; disable the normal path's optional reclamation of static reserved regions.
- If no acceptable live map is prepared, log `[MEMPROBE] STOP` and stop in SEC before memory-allocation HOB creation. Do not fall back to an 8/12GB allocation map.
- Preserve static metadata queries used by early framebuffer logging, avoiding recursive logging failure before map preparation.

These strict checks may reject a physically valid device whose firmware reports a different shape. Change the criteria only after reading its real tables. The default is intentionally incomplete until those data are available.

## Separately gated SMEM research path

`SHENG_24GB_ALLOW_SMEM_FALLBACK=1` is an additional research switch and requires the probe switch. It permits SMEM Item 402 only when non-overlapping raw SDRAM/system-memory entries sum to exactly24GiB and availability fields do not exceed the reported sizes. The generated directory and filenames are separately marked `SMEM`.

**SMEM has no FDT reservation block or initrd/FDT buffer location.** This path cannot reproduce all FDT-specific protections. It retains the static/known board reservations and conservative bank cut, but must not be enabled for a hardware trial until the device's real FDT/iomem and boot-input locations have been compared. It is not the default next step.

## Boot behavior

Probe mode disables automatic GPT repair, automatic legacy boot-slot migration and automatic A/B attribute refresh. It also disables unattended WinPE fast-path boot and menu countdown. A usable display/input and an explicit menu selection are required. Missing UI, a failed loader or a returned loader waits instead of falling through to generic automatic BDS boot.

The incompatible `SHENG_FASTBOOT_TEST_BUILD` combination is rejected after the boot-guard header is included, so both command-line and header-defined test flags are covered.

This is not a general read-only firmware. A user-selected HyperOS/Fastboot action can change boot state, selected EFI/WinPE code can write storage, and firmware log flushing can write a mounted filesystem. Use the read-only ADB collector first and inspect the existing boot/GPT state before any boot experiment.

## Before permanent installation

The main installers now accept explicit `--uefi` and `--uefi-fd` pairs. They prevent silently substituting an upstream8/12GB FD for a custom image, but they do not cryptographically prove that arbitrary files belong to the same build. Preserve build provenance and checksums for the generated IMG, FD and shim.

The24GB device map, high-memory stress results, driver behavior and128GB partition plan are still required. Follow [the investigation and installation plan](../docs/sheng-24gb-128gb.md).
