# D2/E 盲测采集程序：Codex 编码交接方案

日期 2026-12-03。协议 ID：`Z-V2-BLIND-01`。身份：**编码任务书（草案）**，未实机运行，未冻结。

## 0. 用户已确认的决策

| 事项 | 结论 |
|---|---|
| DEV-02 | 采用选项 A：只保留 S1（58/58），作为冻结前的开放核验，**不进训练**，不再采 S2～S5 |
| E 矩阵 | 单速 36 条 + 双速 14 条，尽量贴近第四阶段工况（正向为主、低速、软着陆） |
| 盲测会话 | 两个独立开机会话 B1、B2，各 45 条 |
| 评分口径 | 看哪种好用哪种，但**只能用 D1 和 DEV-02 S1 来选**，在冻结封条里写死。D2/E 解封前不得用来选口径，解封后两种口径都报告 |

## 1. 硬性约束（来自 AGENTS.md 与运行约定）

1. **一类实验一个 VS 项目。** 复用 `ZRFrictionCurrent.vcxproj`，不新建项目。
2. **所有改动只能新增文件。** 下列文件被 `dev_capture.definition()` 计入冻结哈希，改动会使 `Z-V2-DEV-01/-02` 的协议校验失败，**严禁修改**：
   `dev_capture.py`、`dev_plan.py`、`a0.py`、`a0_menu.py`、`src/v2_dev_capture.cpp`、`src/v2_dev_menu.cpp`、`src/e_scan.cpp`、`ZRFrictionCurrent.vcxproj`、`scripts/a_formal.py`、`b1_run.py`、`a0_replay.py`、`v2_dev_capture` 与 `v2_dev_menu` 两个 EXE。
3. **不重编已有 EXE。** 只新增 `v2_blind_menu`，用命令行属性覆盖入口，不改工程文件。
4. **现场只有三种入口。** Codex 在授权范围内运行、VS 运行、双击 EXE。EXE 启动后先介绍目的、运动方式和参数；默认零参数；确认框默认选“否”。
5. **盲测期间不得读取、计算或打印任何电流预测或误差。** 采集只做完整性验收（Watch 连续、到位、保护）。
6. **冻结之前不得上机。** 没有有效封条时，程序在运动前拒绝运行。
7. **独立开机不得推断。** 计划会话、重连、操作者确认都不算证据。`independent_device_start` 保持 `not_verified`，有带时间戳的设备读卡记录才可改为已核实。
8. 预热不加；沿用 120 s 组间静置。
9. 数据备份到 `F:\GoogleDrive\ZR_实验工作区\01_实验结果备份\03_摩擦与残差补偿\Z-V2-BLIND-01\`，写入后回读核对。解封前不放进 Gemini 共享材料。

## 2. 总体架构（照 dev_repeat.py 的方式复用）

```text
v2_blind_menu.exe  ──spawn──▶  blind_capture.py ──import──▶ dev_capture (只覆盖模块全局)
                                   │                            └─ 采集后端 v2_dev_capture.exe（不重编）
                                   ├─ blind_plan.py     点表
                                   └─ freeze/freeze_seal.json  封存门禁
```

`blind_capture.py` 的做法与 `dev_repeat.py` 相同，在调用 `d.run_session` 前覆盖：

```python
d.MANIFEST = HERE/"manifest"/ID
d.ID = ID
d.definition = lambda: spec          # 见 3.2
d.preview = blind_preview            # 原 preview 断言 270 条，必须替换
```

`d.one_trial`、`accepted_ledger`、`check_watch`、`session_csv`、`interblock_rest`、`run_session` 全部原样复用。

## 3. 待写文件

路径前缀均为 `分项实验/03_摩擦与残差补偿/`。

| # | 文件 | 状态 |
|---|---|---|
| 1 | `空载基准_V2/blind_plan.py` | ✅ **已写并离线通过**，Codex 只需复核 |
| 2 | `空载基准_V2/blind_capture.py` | 待写 |
| 3 | `空载基准_V2/make_seal.py` | 待写 |
| 4 | `空载基准_V2/check_blind_plan.py` | 待写 |
| 5 | `src/v2_blind_menu.cpp` | 待写（复制 `v2_dev_menu.cpp`） |
| 6 | `scripts/build_v2_blind.ps1` | 待写 |
| 7 | `空载基准_V2/盲测采集说明.md` | 待写 |
| 8 | 更新 `空载基准_V2/README.md` 与 `方案/README.md` 的登记行 | 待写 |

### 3.1 blind_plan.py（已完成，复核要点）

- `make_blind_plan()` 返回 `{"B1": [45 条], "B2": [45 条]}`，用 `Random(20261203)`，结果确定。
- **D2 40 条**：完全复用 `dev_plan.matrix()[4]` 的 8 个 D1 工况，各 5 次，B1/B2 各 20 条。条件标签 `D2-01`～`D2-08`。
- **锚点**：每个会话两组，组 1 首尾为 D2-01，组 2 首尾为 D2-02；锚点只有 `anchor="start"/"end"` 字段，且属于 D2 的 40 条之内。
- **E 单速 36 条**：终点 12000/16000/19500 pulse × 速度 7.5/12.5/17.5 mm/s，每格 3 正 1 反，TRAP 600 mm/s²，HOLD 4 s，两个会话各 18 条。
- **E 双速 14 条**：高速 12.5/17.5 → 末速 **3/5 mm/s**（训练集没有 3，C1 只有 2/4/6/8）；终点 16000/19500；软着陆 1500/2100 pulse。19500 只做正向（反向行程仅 2500 pulse，装不下双速轨迹）；另加 2 条贴近工艺的 16000 正向重复。
- 与 DEV 点表无交集：E 的终点和速度都不在训练集里。
- 已验证输出：`{'B1': 45, 'B2': 45}`，`D2 40 / E-single 36 / E-dual 14`，B1 锚点位置 001、023、024、045。

### 3.2 blind_capture.py（待写）

**必须导入**：`import dev_capture as d`，`from a0 import digest, require`，`from blind_plan import ID, SESSIONS, make_blind_plan`。

**函数清单**：

| 函数 | 要求 |
|---|---|
| `plan_digest(plan)` | `sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False))` |
| `verify_seal(path=SEAL)` | 见 4。不存在则 `require(False, "模型尚未冻结封存，盲测采集不可开始")` |
| `definition(plan=None)` | `base = d.definition()`；`dict(base, id=ID, role="blind_sealed_D2_E", sessions=plan, seal_sha256=digest(SEAL))`；`files` 在 `base["files"]` 基础上追加 `blind_capture.py`、`blind_plan.py`、`v2_blind_menu` EXE、`src/v2_blind_menu.cpp`。**返回前必须 `json.loads(json.dumps(...))` 规整化**，避免 tuple/list 差异导致 `load(protocol)==spec` 误判 |
| `blind_preview(plan)` | 对 90 条逐条调用 `d.protection_clearance(start, target, d.MEASURE_CAP)` 与 `d.preview_native(t, tmp)`；断言 `len(ids)==len(set(ids))==90`；打印“90 条全部通过 native 点表验证，PVT n 条” |
| `describe(plan, session=None)` | 打印：实验目的（D2 跨会话盲测、E 未见工况盲测）、运动方式（单速 TRAP，双速 PVT）、速度 2～20 mm/s、位置 10,000～22,000 pulse、HOLD 4 s、组间静置 120 s、保护（同 `d.PROTECTION`），并列出本会话点表 |
| `approve(session)` | `MessageBoxW`，标志 `0x124`（默认“否”）。文字含：Z 停稳且有转场余量、R 固定、全路径空载无接触、限位/急停/抱闸/PVT 表 1 可用、现场有人；B2 另加“须为独立开机会话，开机证据以设备读卡记录为准，此处确认不作为开机证据” |
| `main()` | `--preview`、`--session {B1,B2}`；无参数时 `input("选择会话 B1 或 B2（也可输入 1、2），回车退出：")`；`--preview` **不需要封条**；其他路径先 `verify_seal()` 再弹确认框，再 `d.run_session(session, spec)` |

**异常与退出**：与 `dev_capture.main` 相同，`KeyboardInterrupt` 打印“已按现场停止指令退出。已采数据保留。”并 `sys.exit(1)`；`ValueError`、`OSError` 打印并 `sys.exit(1)`。

**绝不允许**：读取 `watch.csv` 的电流列做任何统计；调用 `v2_inference`；打印 `metrics` 里除 `flags` 之外的数值。

### 3.3 make_seal.py（待写）

```text
python -X utf8 make_seal.py --model PATH --inference PATH --evaluation PATH --criteria PATH
                            [--extra PATH ...] --note "文字"
```

- 输出 `空载基准_V2/freeze/freeze_seal.json`，用 `open("x")`，**已存在则拒绝覆盖**。
- 内容：`status="frozen"`、`sealed_at`（本地时区 ISO）、`note`、`files`（相对 `分项实验/` 的 posix 路径 → SHA-256）、`blind_plan_sha256`（`plan_digest(make_blind_plan())`）。
- `files` 必须自动包含 `blind_plan.py`、`blind_capture.py`，以及四个必填参数文件。
- 命令只计算和写文件，**不运行评价、不读取任何 D2/E 数据**。**Codex 编写后不得自行执行本脚本**，封存由用户在 M1 调优结束后决定。

### 3.4 check_blind_plan.py（待写，离线回归，永不启动控制卡或运动）

仿照 `check_dev_capture.py`：

1. 结构断言：45/45；D2 40、E 50（36+14）；D2 工况计数；每个会话 D2 20、E 25；每组首条 `anchor=="start"`、末条 `anchor=="end"`；`id` 唯一。
2. **与训练集不重叠**：E 的 `target` ∉ `{12000,16000,19500}` 以外已训练终点，且 E 速度 ∉ DEV 全部 `speed`；双速末速 `low_speed ∈ {3,5}`，3 不在 C1 的 `{2,4,6,8}` 内。写成对 `dev_plan.make_plan()` 的集合断言。
3. 90 条全部 `blind_preview`（只调用 EXE 的 `--plan`）。
4. **续采回归**：复用 `check_dev_capture.resume_test`，传入 B1 的切片（第 1 组前 3 条 + 第 1 组末条 + 第 2 组首末条）。
5. **封条门禁**：在临时目录构造封条，检查三种情况：缺失时拒绝；有效时通过；篡改任一哈希或 `blind_plan_sha256` 时拒绝。`verify_seal` 因此需接受 `path` 参数。
6. 末行打印一句话摘要，失败时抛 `AssertionError`。

### 3.5 v2_blind_menu.cpp（待写）

以字节方式复制 `src/v2_dev_menu.cpp`，只做 ASCII 替换，**不要重新编码**（文件内含 UTF-8 中文路径字面量 `u8"空载基准_V2/..."`）：

- `dev_capture.py` → `blind_capture.py`
- 错误提示 “V2 development acquisition stopped.” → “V2 blind acquisition stopped.”

### 3.6 build_v2_blind.ps1（待写）

照 `build_v2_dev.ps1`，但**只含一条**：

```powershell
Build-DevelopmentEntry 'e_scan' 'CloseoutCaptureSource' 'v2_blind_menu.cpp' 'v2_blind_menu'
```

输出到 `bin\x64\Release\v2_blind_menu\`。**编译前先检查没有 `ZRFrictionCurrent.exe` 进程在运行**，有则停止并提示，避免编译负载干扰实机采集。

### 3.7 文档

`盲测采集说明.md` 须包含：协议 ID、点表摘要（D2 8 工况、E 36+14、锚点方案）、会话分配、现场入口 EXE 路径、保护参数、冻结门禁说明、独立开机证据规则、备份路径、**预注册的评分口径规则**（第 1 节第四行）、封存清单。再在 V2 README 和方案/README 各加一行登记，标明“待封存，未上机”。

## 4. 封存门禁细则

`verify_seal()` 依次检查，任何一项失败都要给出中文错误并终止：

1. 封条文件存在，`status=="frozen"`，`files` 不少于 6 项。
2. 对每个 `files` 条目重新计算哈希，必须与封条一致（防止冻结后改模型或推理代码）。
3. `blind_plan_sha256 == plan_digest(make_blind_plan())`（防止点表被改）。
4. 协议 `definition()` 内再记录 `seal_sha256=digest(SEAL)`，之后 `run_session` 的 `load(protocol)==spec` 会把封条与协议绑在一起。

## 5. 验收命令（Codex 完成后依次跑）

```powershell
$py = "$env:USERPROFILE\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd 分项实验\03_摩擦与残差补偿\空载基准_V2
& $py -X utf8 check_blind_plan.py                 # 离线回归，应全部通过
& $py -X utf8 blind_capture.py --preview          # 90 条 native 校验，不需要封条
cd ..; .\scripts\build_v2_blind.ps1               # 只生成 v2_blind_menu
```

另外必须核对：

- `git status` 中**没有**第 1 节第 2 点列出的文件出现修改。
- `Z-V2-DEV-01` 与 `Z-V2-DEV-02` 的 `protocol.json` 仍与 `dev_capture.definition()` 一致（例如运行 `check_dev_capture.py`，应仍通过）。
- 无封条时 `blind_capture.py --session B1` 在弹出确认框前就报“模型尚未冻结封存”并退出码 1。

## 6. 禁止事项

- 不执行任何实机运动或读卡；`--preview` 只调用 EXE 的 `--plan`。
- 不运行 `make_seal.py`，不创建 `freeze_seal.json`。
- 不读取 D2/E 的任何数据，也不为 D2/E 写预测或评价代码（M5 另行编写，且只能在封存后）。
- 不改动第 1 节列出的受保护文件，不重编 `v2_dev_capture`、`v2_dev_menu`。
- 不在方案文档里把 D2/E 写成“已验证”或“已冻结”。

## 7. 后续（不在本任务内）

| 步骤 | 内容 |
|---|---|
| M1 | 用 D1 和 DEV-02 S1 做调优，排查覆盖缺失，并按 D1/DEV-02 选定评分口径 |
| M2 | 写评价标准文件，运行 `make_seal.py` 封存 |
| M4 | 现场在两次独立开机下采集 B1、B2 |
| M5 | 写一次性解封评价脚本，报告两种口径的结果 |
