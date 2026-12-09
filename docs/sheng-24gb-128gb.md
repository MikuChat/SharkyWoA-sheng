# sheng 24GB RAM / 128GB storage: installation audit and adaptation plan

初次审计于 2026-12-08 完成，上游版本于 2026-12-09 同步（北京时间）。本分支用于小米平板 6S Pro 12.4（sheng，SM8550）的 **24GB 改装内存、128GB 存储**。本机内存图、24GB 实机启动和压力测试仍待验证。

## 1. 固定基线与当前结论

| 项目 | 基线 |
| --- | --- |
| 集成仓库 | `SharkyWoA/SharkyWoA-sheng`，`5449fa96cce8dea1203a8c8de34d9e56190b8314` |
| 用户 fork | `MikuChat/SharkyWoA-sheng` |
| 上游安装包 | v1.5.3，2026-12-09 04:54 北京时间 |
| UEFI 子模块 | `SharkyWoA/UEFI-sheng`，`085ece56481153e77a8d3d12c962f190005a3061` |
| 官方包中的 RAM 配置 | 8GB / 12GB；没有已发布的24GB专用镜像 |
| 当前24GB实机证据 | 尚未取得：Android FDT、非隐藏的 iomem、实际 GPT、Windows 压测 |

**24GB有合理的适配路线。** 当前UEFI已经能读ABL传入的FDT和高通SMEM Item 402，64位字段也能描述相应地址。重点是验证真实内存区间、排除改装机的保留洞，并让临时IMG与永久FD始终使用同一个定制版本。

本分支中的 `--ram 24` 是实验性定制固件入口，不表示已验证硬件支持。没有定制IMG时会拒绝继续；永久或自动更新还必须显式指定定制FD。

## 2. 这个项目能做什么

这是在sheng上运行Windows 11 ARM64的完整集成项目，包含UEFI/ACPI、UFS、Windows驱动、Adreno740图形栈及WinPE自动安装工具。README、release和贡献者实机报告覆盖桌面、触控、键盘、Wi-Fi/蓝牙、音频、USB、外接显示等；功能覆盖与所有应用长期稳定运行是不同的验证层级。

v1.5.0增加单槽多系统菜单，将BootShim与UEFI FD追加到原厂HyperOS boot镜像，保留其中的Android内核。菜单能启动Windows、HyperOS及检测到的ARM64 Linux引导器。它没有承诺自动接管已有的UniXNU/macOS/iPadOS安装。

用户此前曾在boot_b使用UniXNU启动macOS；这是历史状态，当前槽位和分区必须重新读取。不要根据历史记录直接覆盖boot_b，也不要让安装器自动迁移未经识别的旧引导。

## 3. 上游使用与刷入流程

### 准备

1. 下载并解压官方安装包 `SharkyWoA-sheng-installer-v1.5.3.zip`。包内提供 8GB/12GB 版固件、驱动和工具。Windows ISO 需另行准备。改装机的 `--ram 24` 入口位于本分支的安装脚本，等定制固件验证后，再通过 `--release-dir` 指向解压的官方安装包以使用配套资产。[v1.5.3 发布页](https://github.com/SharkyWoA/SharkyWoA-sheng/releases/tag/v1.5.3)
2. 另备Windows 11 **ARM64** ISO。x64 ISO不能替代ARM64系统镜像。
3. Windows电脑使用Python 3.9+和Android Platform Tools；7-Zip和wimlib可用于ISO/WIM处理，否则安装器使用Mount-DiskImage和DISM。macOS/Linux使用Python、fastboot、wimlib、dosfstools、mtools。
4. 保存本机数据、当前boot镜像和GPT备份；确定设备 `product=sheng`、bootloader已解锁、当前槽位及恢复路径。
5. 对这台改装机，先完成下文的内存及存储采证，再生成实际分区方案。

**版本差异：** README标称26H2，`components.toml`标记26300.9457，但两个安装脚本的自动下载URL实际指向25H2 build26200.6584 en-US ARM64。自备ISO决定真正安装的语言和版本，不能把自动下载描述为26H2。

### 双系统的实际写入顺序

普通8/12GB受支持设备的入口是 `installer\install.bat`（Windows）或 `./installer/install.sh`（macOS/Linux）。交互选择全新安装、RAM配置、dual、Windows容量、ISO和账户。

实际动作如下：

1. 从fastboot取得userdata大小。
2. 生成并刷入LUN0 GPT，划出winesp、winstage和win11。
3. 将WinPE FAT32镜像刷入winstage，并擦除winesp。
4. 临时 `fastboot boot` UEFI镜像。
5. WinPE格式化目标Windows/ESP分区、应用WIM、注入驱动、写BCD并重启。
6. 选择 `--flash-uefi dualboot` 时，在WinPE内修补当前原厂HyperOS boot槽位，安装永久单槽菜单。

**本机不要立即执行这个默认流程。** 第4节说明了上游GPT模板和userdata处理不适合直接用于未知布局的原因。

### 各模式会影响什么

| 模式 | 实际影响 |
| --- | --- |
| dual + 默认repartition=yes | 改LUN0 GPT，缩小userdata边界；写winstage，重建winesp和Windows分区 |
| single | 擦super作为WinPE阶段盘，擦rescue作为ESP，格式化userdata安装Windows；Android被破坏 |
| update-drivers | 保留Windows分区内容，但仍写winstage、擦/重建ESP，并可能更新引导 |
| flash-uefi=no | 安装器不直接永久刷boot；仍会执行相应磁盘安装操作 |
| flash-uefi=legacy-slot | 写非当前boot槽并切槽；当前已有其他引导时不能盲用 |
| flash-uefi=dualboot / auto | 在WinPE内修补或更新boot；要求IMG与FD配对 |
| dry-run | 仅在电脑准备payload；不要把它等同完整磁盘/实机验证 |

临时 `fastboot boot` 只代表fastboot本身不永久写boot镜像。上游UEFI启动逻辑会执行GPT修复、旧槽迁移和重试计数刷新；所以它也不天然是只读诊断。实验固件的具体禁写范围见补丁说明。

## 4. 128GB存储必须先核对什么

### 4.1 GPT模板并非读取本机后修改

`installer/gen_dual_gpt.py`硬编码OS3.0.303.0的分区1–28、GUID、LBA、4096字节逻辑扇区和userdata起点3094592，再结合当前userdata大小反推磁盘尾部。已有重分区、改装UFS或其他系统时，这个推导可能不成立。

因此须从本机取得各LUN实际容量、逻辑扇区大小、分区起止、名称、GUID及主/备GPT，再决定新分区方案。不要根据“128GB”标签直接套用其他机器的GPT文件。

### 4.2 缩分区不等于缩文件系统

脚本直接写更小的userdata分区边界；默认 `--wipe-userdata=no`，没有迁移加密数据，也没有执行ext4/F2FS文件系统缩容。已有数据很少也不足以保证安全。能保留Android系统与能无损保留原userdata内容是两个不同问题。

可行安装安排应在实际备份与布局核实后选择：恢复到合适布局并重建userdata，或采用经过验证的迁移/缩容方案。该步骤涉及数据删除，必须给用户展示实际目标分区和容量再执行。

### 4.3 需要的空间

| 新分区 | 上游默认容量 |
| --- | ---: |
| winesp | 300MiB |
| winstage | 9GiB |
| win11 | 64GiB |
| Android userdata | 脚本要求至少保留16GiB |

默认新增占用约73.293GiB，意味着原userdata至少需约89.293GiB才能通过脚本的容量条件。128GB可以在容量上容纳双系统，但具体Android余量取决于真实UFS和现有布局。Windows官方最低存储要求64GB；上游代码允许32GiB并不等于适合长期使用。

WinPE选盘还包含按4K扇区和容量选择磁盘的逻辑。安装时应核对UFS身份和分区名，避免把外接大容量磁盘作为目标。

## 5. 24GB内存问题的定位

### 5.1 实际启动链

原厂XBL/DDR初始化 → ABL及其FDT/SMEM → BootShim → UEFI MemoryMapLib → EFI内存图 → Windows物理内存管理 → 设备DMA。

UEFI无法凭空补出底层固件没有初始化的RAM。若Android的MemTotal仍接近原容量，先同时核对FDT/SMEM报告的RAM区间、内核容量限制和保留区；若底层报告也没有新增RAM，再转查改装后的DDR初始化。MemTotal较小本身不能证明新增内存未初始化。若这些证据确认24GB已经可用，则优先处理UEFI内存图和驱动地址限制。设置界面的“内存扩展”不等于物理RAM。

### 5.2 动态来源已经存在

当前 `Library/MemoryMapLib/MemoryMapLib.c`：

- 先读ABL FDT；
- 失败后读Qualcomm SMEM Item 402；
- 两者都失败时，原版回退到编译时8/12GB静态表；
- RAM区间用64位基址和长度；
- 当前允许低bank位于0x80000000–0x100000000，高bank位于0x880000000–0x1000000000；
- 源码注释有24GB范围，但这不是24GB实机验证报告。

若24GB保持常见2GiB低bank与22GiB高bank的布局，最高端可能为0xE00000000（56GiB物理地址）。**这个地址仅解释寻址范围，不能作为本机真实区间直接刷入。**

### 5.3 保留洞才是当前关键

UEFI PR #2提供16GB实机iomem及12GiB触页压力测试，Windows约14.7GiB可用。已知高bank低段的2MiB硬洞：

| RAM | 硬洞开始 |
| --- | --- |
| 8GiB | 0x8BB300000 |
| 12GiB | 0x8B9D00000 |
| 16GiB | 0x8B8700000 |

24GB的位置尚未采集。不能依据前三个样本线性外推后将推算值当成已验证地址。社区16GB旧静态补丁仍保留12GB低段边界，与后来实机证据有冲突，不能直接改成24GB照搬。

### 5.4 路线比较

| 方法 | 用途及判断 |
| --- | --- |
| 动态FDT/SMEM + 本机保留区 | 正式适配首选；以实际区间构造内存表 |
| 动态24GB + 暂留高bank前1GiB | 第一次实验构建默认只接受完整FDT路径；避免猜测移动硬洞，牺牲一部分可用RAM；仍需实机检查 |
| 根据本机数据生成24GB静态表 | 动态来源无法使用时的后备；必须固定硬件/固件证据，不能猜长度 |
| 先限定已知安全RAM再定位高段 | 隔离“能启动”与“高地址出错”；不代表完整24GB适配 |
| 借鉴UniXNU内存切割和测试 | 可参考FDT、memreserve、输入缓冲保护；Windows应保留自己的设备保留区 |
| 只改SMBIOS容量或末段长度 | 不能证明增加的RAM可用，也无法排除硬洞 |
| 直接刷另一机型XBL/DDR固件 | 缺乏本机依据，当前不采取 |

### 5.5 DMA不能统一加宽

主线 `scripts/FixWcn7850PciePm.ps1`当前将WCN7850的 `DmaAddressWidth`设为35。它约束coherent控制环分配；sheng高bank从34GiB起，35位限制把这些环排除在高bank之外，而不是限制Windows只能使用某个总容量。

因此不会为了24GB将所有DMA限制统一改为36/64。GPU、Wi-Fi、UFS、USB需要分别保留驱动要求，并在高内存占用下并发验证。

Windows 11 ARM64本身不是24GB的容量障碍：Home上限128GB，Pro上限2TB。

这轮还审计了固定版本的Adreno740-KMD、QcomWcn7850、QcomUsb、SM8550Kit与UEFI UFS。GPU保留36位物理地址，高RAM显示通过SMMU映成低地址IOVA，UEFI UFS对高地址缓冲区使用低4GiB中转；未发现必须因24GB统一改位宽的证据。Wi-Fi运行时数据面及Windows USB/存储组件不全在这些开源源码中，仍要实机验证。

另一个待核对点是GPU的 `A740_HBB=16`（highest bank bit）。它是DDR地址组织相关参数，不是16GB容量限制；若改装内存改变bank/rank组织，可能需要核对正常Android的HBB/UBWC配置。当前没有证据支持直接修改它。


## 6. 先采集，再确定本机内存图

仅需Python和ADB，可在Windows电脑执行：

```bat
python tools\collect_sheng_evidence.py --adb C:\path\to\adb.exe --output out\sheng-evidence
```

手机/平板应正常进入Android，开启USB调试并授权电脑。若设备已具备su且用户允许读取受限的内存图：

```bat
python tools\collect_sheng_evidence.py --adb C:\path\to\adb.exe --su --output out\sheng-evidence-root
```

这个工具只读：不解锁、不root、不重启、不刷入、不改变分区；`--su`只调用已有su执行读取。多设备时必须显式选择。输出中的失败和隐藏地址会保留为缺失证据，不能当成0字节RAM。

原始FDT/设备树可能含设备标识，应保存在本机并私下提供。默认out目录被gitignore排除，**不要把实机原始资料推到公开仓库**。

至少需要：

- device=sheng与构建版本；
- MemTotal和真实FDT `/memory/reg` / `ddr_size`；
- 非全0的 `/proc/iomem`，以及可读时的memblock memory/reserved；
- FDT reserved-memory及memreserve；
- UFS实际容量、分区起止、逻辑扇区与名称；
- 后续UEFI `[MEMMAP]` / probe日志。

FDT里的保留区、硬件不能访问的洞、Linux自己的CMA/vmemmap分配须逐项分清。第一轮宁可暂时保留可疑区域，后续有实机证据再回收。

## 7. 验收顺序

1. 对比Android识别容量、FDT/SMEM原始bank与可用内存；确认底层DDR初始化成立。
2. 核对实验UEFI的来源标记及每个EFI可用区间，确认没有硬洞或保留区交叠。
3. 临时启动受控UEFI/WinPE；先验证小规模读写，再让测试实际触及本机新增的物理RAM区间。新增区间由实测FDT/EFI内存图确定，并结合超过16GiB的实际驻留页读写校验；不能只凭申请量、任务管理器占用或物理地址大于16GiB判定。
4. 完成触页/写读校验与高内存占用测试，记录是否出现WHEA、重启或数据损坏。
5. 在高内存占用下并发测试Wi-Fi、GPU、UFS和USB，再核对睡眠/休眠及冷启动。
6. 基于真实128GB GPT确定安装与恢复方案，再执行安装。
7. IMG与FD配对、启动链验证后，才配置永久引导。

“任务管理器显示24GB”、一次进桌面、主机模拟测试通过，都不能单独替代上述实机验收。可用内存扣除固件和设备保留区后小于标称24GB属于可能的正常现象，具体值以实测为准。

## 8. 本分支的实际改动与验证边界

- 16个子模块URL改为绝对上游地址，单独fork主仓也能取得正确子仓。
- 两个平台安装器增加实验性 `--ram 24` 与 `--uefi-fd`；24GB必须显式指定IMG，永久/自动更新必须显式指定FD，不再混用上游8/12GB FD。
- 增加只读ADB采证工具及mock回归测试。
- 提供[可应用的UEFI源码补丁及构建说明](../patches/README.md)，保持上游子模块固定提交不变。
- 实验固件默认只接受完整FDT路径；SMEM研究路径需额外开关。默认路径失败时不会为了继续启动而丢掉FDT输入保护。
- 实验固件关闭自动GPT修复、自动槽位迁移/刷新及自动WinPE/菜单倒计时，要求手动选择启动项。

已完成的是源代码修改和主机测试。尚未完成完整AARCH64固件交叉编译、24GB实机启动、完整内存压力测试和本机128GB分区方案。检查记录见[checkpoint](24gb-checkpoint.md)。

## 9. 源码与证据

- [当前 v1.5.3 发布记录](https://github.com/SharkyWoA/SharkyWoA-sheng/releases/tag/v1.5.3)
- [当前 UEFI 基线](https://github.com/SharkyWoA/UEFI-sheng/tree/085ece56481153e77a8d3d12c962f190005a3061)

以下源码链接保留初次审计时的提交版本。

- [主仓README，固定基线](https://github.com/SharkyWoA/SharkyWoA-sheng/blob/58ad5c645e563dd8eab35db3f2d737cad8092797/README.md)
- [v1.5.0发布记录](https://github.com/SharkyWoA/SharkyWoA-sheng/releases/tag/v1.5.0)
- [安装器](https://github.com/SharkyWoA/SharkyWoA-sheng/blob/58ad5c645e563dd8eab35db3f2d737cad8092797/installer/install.sh)
- [GPT生成器](https://github.com/SharkyWoA/SharkyWoA-sheng/blob/58ad5c645e563dd8eab35db3f2d737cad8092797/installer/gen_dual_gpt.py)
- [Windows payload](https://github.com/SharkyWoA/SharkyWoA-sheng/blob/58ad5c645e563dd8eab35db3f2d737cad8092797/installer/generate_payload.py)
- [UEFI动态内存图](https://github.com/SharkyWoA/UEFI-sheng/blob/af63beba7c1d3f5c0b5f51cdc21653ce52011d13/Library/MemoryMapLib/MemoryMapLib.c)
- [UEFI自动引导逻辑](https://github.com/SharkyWoA/UEFI-sheng/blob/af63beba7c1d3f5c0b5f51cdc21653ce52011d13/Include/ShengAutoBoot.c)
- [16GB实机硬洞修复与压力测试，PR #2](https://github.com/SharkyWoA/UEFI-sheng/pull/2)
- [社区16GB笔记，主仓PR #9](https://github.com/SharkyWoA/SharkyWoA-sheng/pull/9)
- [GPU地址/HBB定义](https://github.com/SharkyWoA/Adreno740-KMD/blob/31a55df3cb5b4946fa8000948ebcb1c20dd15094/src/adreno740.h)
- [GPU物理地址分配](https://github.com/SharkyWoA/Adreno740-KMD/blob/31a55df3cb5b4946fa8000948ebcb1c20dd15094/src/hw.c)
- [UEFI UFS高地址中转](https://github.com/SharkyWoA/UEFI-sheng/blob/af63beba7c1d3f5c0b5f51cdc21653ce52011d13/Drivers/ShengUfsHcDxe/ShengUfsHcDxe.c)
- [当前Wi-Fi DMA策略](https://github.com/SharkyWoA/SharkyWoA-sheng/blob/58ad5c645e563dd8eab35db3f2d737cad8092797/scripts/FixWcn7850PciePm.ps1)
- [Windows ARM64内存上限](https://learn.microsoft.com/en-us/windows/win32/memory/memory-limits-for-windows-releases)
- [Windows 11存储要求](https://www.microsoft.com/en-us/windows/windows-11-specifications)

本文件记录软件调查和实验设计，不把未取得的实机证据标为通过。
