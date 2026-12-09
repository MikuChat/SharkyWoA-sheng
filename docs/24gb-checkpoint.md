# 24GB adaptation checkpoint — 2026-12-08

## Status

`source_preparation_complete / full_firmware_build_pending / hardware_validation_pending`

Work branch: `work/sheng-24gb-20261208` in `MikuChat/SharkyWoA-sheng`.
The initial 2026-12-08 checkpoint used main commit `58ad5c645e563dd8eab35db3f2d737cad8092797` and UEFI commit `af63beba7c1d3f5c0b5f51cdc21653ce52011d13`.

On 2026-12-09 the branch synced upstream v1.5.3 at `5449fa96cce8dea1203a8c8de34d9e56190b8314` and its UEFI submodule at `085ece56481153e77a8d3d12c962f190005a3061`. The existing 24GB patch applies cleanly to that UEFI revision. A full firmware build and device validation are still pending.

## Device facts and missing evidence

The requested target is sheng with modified24GB RAM and128GB storage. These are the owner's stated specifications. A previous UniXNU setup is relevant to boot-slot preservation; its present layout has not been read in this work.

No live device evidence was collected in this session. Missing inputs are the real Android memory total, unredacted iomem, FDT/reservations, actual UFS layout and current boot-slot contents. Do not substitute the synthetic test fixtures for device evidence.

## Completed changes

1. Fixed 16 relative submodule URLs for use from an independently forked main repository.
2. Added explicit custom IMG/FD routing to both installers. Experimental24GB requires an explicit IMG; persistent/auto routes require its explicit FD. No implicit stock8/12GB FD substitution.
3. Added a read-only ADB collector and reproducible mock tests; includes memblock files when readable.
4. Added the pinned UEFI source patch with strict default FDT-only24GB discovery, conservative exclusion of the high-bank first 1GiB, preserved reservations and allocation-stage rejection on missing evidence.
5. Kept SMEM fallback as a separately gated research path because it cannot preserve every FDT-specific input/reservation.
6. Disabled automatic GPT/slot mutation, unattended WinPE fast path and countdown in the probe; require explicit menu selection.
7. Wrote the installation/128GB audit, adaptation choices, provenance and patch/build instructions.

## Initial checkpoint validation (2026-12-08)

| Check | Result |
| --- | --- |
| Patch SHA-256 | `a9cb73019d66739e6930885aebe8c6caa27a2c23363153d5021b81e901e5d641` |
| Patch apply on exact pinned UEFI | Passed clean-context check and local application |
| Memory map policy | 25 actual-C host cases with UBSan passed |
| Menu behavior | Daily behavior preserved; probe fast path/countdown disabled; no UI blocked; explicit selection works; blocked/returned loaders do not fall through |
| Incompatible probe + fastboot-test | Rejected for CLI-defined and header-defined flags |
| Installer routing | 9 early-refusal cases and 7 real payload byte-routing cases passed within 4 unittest groups |
| ADB collector | 9 mock integration cases passed, including raw binary preservation and failed/hidden data handling |
| Existing offline boot-image patcher | Self-test passed |
| Shell syntax / Python compile | Passed for changed scripts and test harnesses |
| Windows BAT | CRLF preserved and embedded Python syntax checked; native cmd execution pending |
| Full AARCH64 UEFI build | Not performed |
| Physical24GB RAM access / Windows stability | Not tested |

Reproducible main-repository checks:

```bash
python3 tests/test_custom_uefi_selection.py
python3 tests/test_collect_sheng_evidence.py
python3 installer/patch_dualboot.py --self-test
bash -n installer/install.sh
```

After applying the UEFI patch as described in `patches/README.md`:

```bash
python3 uefi/UEFI-sheng/tests/test_memory_probe_host.py
python3 uefi/UEFI-sheng/tests/test_probe_boot_policy.py
bash -n uefi/UEFI-sheng/scripts/build_local.sh
```

The main branch's upstream installer still carries a hardcoded GPT template and does not shrink Android's filesystem. This work documents that concrete blocker but does not claim to have generated a safe128GB repartition plan without reading the disk.

## Next work, in order

1. Collect Android evidence privately using `tools/collect_sheng_evidence.py`; compare physical RAM/FDT and verify unredacted addresses. If memblock is unavailable, record that limitation rather than invent a map.
2. Inspect current boot slots and all UFS GPTs, including actual capacity, sector size, partition boundaries, names and GUIDs. Preserve the original images before a planned write.
3. Determine the24GB hard hole and other board reservations. Also compare the normal Android HBB/UBWC setting before changing the fixed GPU `A740_HBB=16` parameter.
4. Pin and build the complete AARCH64 firmware in a compatible build environment. Record all source revisions and output hashes; verify the IMG, FD and shim belong to the same build.
5. Conduct controlled temporary boot and high-memory tests. A menu, desktop or rounded SMBIOS capacity alone is insufficient. Check the EFI map, Windows visible RAM and high-memory read/write stress with concurrent GPU/network/storage use. Cover the newly exposed physical ranges identified from the device's real map; an address above16GiB alone does not prove additional capacity because even the8GB configuration has a high bank starting at34GiB.
6. Produce a concrete128GB installation/recovery plan from the real GPT; only then execute any destructive partition step or permanent boot change authorized for that concrete plan.

No outside issue, comment or pull request was submitted. The source experiment is intended to remain reviewable in the owner's fork.
