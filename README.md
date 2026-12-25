# DBCStudio Lite

一个仿 DBCStudio 的桌面版 **DBC / CAN 通信矩阵**编辑工具，基于 **Python 3.11 + PyQt5** 实现。支持 DBC 基本编辑、Excel 导入导出与多文件合并重组、撤销重做，以及 **DBC ↔ AUTOSAR Classic ARXML 双向互转**，并内置矩阵一致性校验（位重叠、DLC 越界、重复 ID 等）。

> 详细功能说明、Excel 表格格式、ARXML 导出选项与已知限制见 [app/README.md](app/README.md)，版本变更见 [CHANGELOG.md](CHANGELOG.md)。

## 功能一览

- **Ribbon 界面**：文件 / 开始 / 导入导出 / 视图与帮助 四个选项卡
- **DBC 编辑**：报文与信号的增删改，双击表格编辑，60 步撤销/重做
- **Excel 导入导出**：`Messages` / `Signals` 双工作表，支持合并到当前网络或整体替换
- **DBC ↔ ARXML**：AUTOSAR Classic 4.0.3 ~ 19.11.0，保留换算、单位、值表、有符号性与注释
- **矩阵校验**：位重叠（Intel/Motorola）、DLC 位越界、重复 ID/名称、悬空节点、复用器异常等
- **系统剪贴板**：报文/信号复制粘贴跨实例可用，支持多选批量删除

## 快速开始

### Windows 便携版（推荐）

把内嵌运行时（Python 3.11 + PyQt5 + openpyxl）放入仓库根目录的 `runtime/` 后，双击：

```
启动DBCStudioLite.bat
```

也可把 `.dbc` / `.arxml` 直接拖到 bat 图标上打开。

### 从源码运行

```bash
pip install -r app/requirements.txt
python app/run.py                      # 启动空白工程
python app/run.py app/examples/demo.dbc  # 打开示例 DBC
```

## 项目结构

```
DBCStudioLite/
├── 启动DBCStudioLite.bat / 使用说明.txt   # Windows 便携版入口
├── runtime/                             # 内嵌运行时（不入库）
├── app/                                 # 全部源码（入口 run.py）
│   ├── dbc_model.py / dbc_parser.py     # 数据模型与 DBC 解析序列化
│   ├── arxml_io.py / excel_io.py        # ARXML 与 Excel 读写
│   ├── validate.py / io_utils.py        # 矩阵校验与原子写盘
│   └── examples/demo.dbc                # 示例通信矩阵
├── tests/                               # 回归测试（往返、校验、性能）
└── .github/workflows/ci.yml             # GitHub Actions CI
```

## 测试

```bash
python -m unittest discover -s tests -v
```

## 范围与限制

- 离线单机版，**不含联网自动更新与授权校验**
- ARXML 聚焦 AUTOSAR Classic CAN 通信矩阵，不支持 LIN / FlexRay / SOME/IP 等其他总线
- 对接第三方 AUTOSAR 工具链（如 Vector / DaVinci）前请在目标工具中实测
