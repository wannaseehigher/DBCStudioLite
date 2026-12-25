# DBCStudio Lite

一个仿 DBCStudio 的桌面版 DBC 文件维护工具，基于 **Python 3.11 + PyQt5** 实现，对标「古德曼汽车工业」公众号文章中介绍的核心功能：Ribbon 界面、DBC 基本编辑、Excel 导入与重组、复制粘贴、撤销重做、DBC ↔ ARXML 双向互转。

## 快速开始

```bash
pip install -r requirements.txt
python3 run.py                      # 启动空白工程
python3 run.py examples/demo.dbc    # 直接打开示例 DBC
```

在 Linux 无图形会话下可用 `xvfb-run -a python3 run.py` 启动。

## 功能一览

| 功能 | 实现说明 |
|---|---|
| Ribbon 界面 | 文件 / 开始 / 导入导出 / 视图与帮助 四个选项卡，分组大按钮 |
| DBC 基本编辑 | 报文（ID、扩展帧、名称、DLC、发送节点、注释）与信号（起始位、长度、字节序、符号、Factor/Offset、范围、单位、接收节点、复用器、值表、注释）的增删改；双击表格即可编辑 |
| 节点管理 | 手工维护节点列表，编辑时自动补全报文中出现的节点 |
| 复制与粘贴 | 报文 / 信号复制粘贴为副本，自动避开 ID 与名称冲突；支持多份 DBC 合并重组 |
| 撤销与重做 | 快照栈（最多 60 步），覆盖全部编辑、导入、合并操作；`Ctrl+Z` / `Ctrl+Y` |
| Excel 导入 / 导出 | 两个工作表 `Messages`、`Signals`；导入支持「合并到当前网络」与「替换当前网络」 |
| DBC ↔ ARXML | 打开 `.arxml` 解析 CAN 通信矩阵并转回 DBC；导出 ARXML 可配置 Network Name、Package Name、AUTOSAR Classic 版本 |
| 矩阵一致性校验 | 检查位重叠（Intel/Motorola）、DLC 位越界、重复 ID/名称、ID/DLC 范围、悬空节点、复用器与数值范围异常，并以列表展示 |
| 筛选与日志 | 按 ID / 名称 / 节点 / 信号名实时过滤报文；支持多选批量删除、系统剪贴板复制粘贴；底部操作日志与状态栏统计 |

## Excel 表格格式

**Messages 工作表**

| ID | Name | DLC | Transmitter | Comment |
|---|---|---|---|---|
| 0x100 | VehicleSpeed | 8 | VCU | 车速与里程报文 |

**Signals 工作表**

| Message ID | Message Name | Signal Name | Start Bit | Length | Byte Order (0=Motorola,1=Intel) | Signed | Factor | Offset | Min | Max | Unit | Receivers | Multiplexer | Comment | Value Table |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

- `ID` / `Message ID` 支持 `0x100`、十进制 `256` 或十六进制 `100`。
- `Value Table` 格式：`0=OFF;1=ON;2=ERROR`。
- 表头兼容常见中英文别名（如「报文名」「信号名」「起始位」等）。

## ARXML 导出选项

- **Network Name**：CAN 集群短名
- **Package Name**：顶层 AR-PACKAGE 短名
- **AUTOSAR 版本**：4.0.3 ~ 19.11.0，写入对应 `xsi:schemaLocation`

导出结构包含 `CAN-CLUSTER`（`CAN-CLUSTER-VARIANTS / CAN-CLUSTER-CONDITIONAL`）、`CAN-PHYSICAL-CHANNEL`、`CAN-FRAME`、`I-SIGNAL-I-PDU`、`I-SIGNAL`、`CAN-FRAME-TRIGGERING`、`PDU-TRIGGERING`、`I-SIGNAL-TRIGGERING`、`I-SIGNAL-I-PDU-TRIGGERING` 与 `CAN-NODES`，并保留物理值换算（COMPU-METHOD）、单位（`UNIT/DISPLAY-NAME`）、有符号性（`SW-BASE-TYPE`）、值表（TEXTTABLE）、注释（`DESC/L-2`）与节点收发关系。导出的 ARXML 可再被本工具导入，形成往返校验；导入同时兼容旧版简化结构。

由于 AUTOSAR TEXTTABLE 语义不含独立的最小/最大值字段，带值表信号的 min/max 在 ARXML 往返中不会保留；对接第三方 AUTOSAR 工具链前请在目标工具中实测。

## 快捷键

| 快捷键 | 操作 |
|---|---|
| `Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z` | 撤销 / 重做 |
| `Ctrl+S` | 保存 DBC |
| `Ctrl+C` / `Ctrl+V` | 复制 / 粘贴选中报文或信号 |
| `Delete` | 删除选中信号（若焦点在信号表）或报文 |

## 目录结构

```
DBCStudioLite/
├── 启动DBCStudioLite.bat / 使用说明.txt   # Windows 便携版入口
├── runtime/                             # 内嵌 Python 3.11 + PyQt5 + openpyxl（不入库）
├── app/
│   ├── run.py / run.pyw                 # 启动入口
│   ├── main_window.py                   # 主窗口、对话框与交互
│   ├── ribbon.py                        # Ribbon 风格工具栏
│   ├── dbc_model.py                     # DBC / ARXML / Excel 共用数据模型
│   ├── dbc_parser.py                    # DBC 解析与序列化
│   ├── arxml_io.py                      # AUTOSAR Classic ARXML 读写
│   ├── excel_io.py                      # Excel 读写与 DBC 合并重组
│   ├── io_utils.py                      # 原子文件写入
│   ├── validate.py                      # 矩阵一致性校验
│   ├── undo.py                          # 撤销重做栈
│   ├── examples/demo.dbc                # 示例通信矩阵
│   └── requirements.txt
├── tests/
│   ├── test_roundtrip.py                # 往返与元数据回归测试
│   └── test_quality.py                  # 校验、原子写、异常输入与性能回归
└── .github/workflows/ci.yml             # GitHub Actions 回归测试
```

## 回归测试

```bash
python3 -m unittest discover -s tests -v
# Windows 便携版（仓库根目录已放入 runtime 时）
runtime\python.exe -m unittest discover -s tests -v
```

## 范围与限制

- 离线单机版：**不含联网自动更新与商业授权校验**（原版的自动更新依赖其服务端）。
- ARXML 聚焦 **AUTOSAR Classic CAN 通信矩阵**；不支持 LIN / FlexRay / SOME/IP、诊断 DID、Multiplexed Signal 的复杂扩展等。
- DBC 解析覆盖常见元素（VERSION / NS_ / BU_ / BO_ / SG_ / BO_TX_BU_ / CM_ / BA_DEF_ / BA_ / VAL_ / VAL_TABLE_），极少数私有扩展属性会以忽略处理。
