<div align="center">

<img src="docs/assets/banner.svg" alt="DBCStudio Lite" width="100%">

**让 CAN 通信矩阵回归一张表格的简单。**

[![CI](https://github.com/wannaseehigher/DBCStudioLite/actions/workflows/ci.yml/badge.svg)](https://github.com/wannaseehigher/DBCStudioLite/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![GUI](https://img.shields.io/badge/GUI-PyQt5-41CD52?logo=qt&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows11&logoColor=white)
![Tests](https://img.shields.io/badge/tests-18%20passing-2EA043)
![Version](https://img.shields.io/badge/version-1.1.0-blue)

</div>

---

你一定经历过这样的场景：矩阵在 Excel 里改到第 37 版，CANoe 里的 DBC 还是旧的，两份 ARXML 谁也说不清哪份是对的，最后发现某条信号和邻居的位**悄悄重叠**了……

**DBCStudio Lite 就是为此而来。** 它把报文、信号、节点放回一张清爽的表格里，用 Ribbon 界面完成增删改查，在 **DBC、Excel、AUTOSAR ARXML** 三种格式之间自由穿梭，还在你保存前替你盯着那些容易翻车的细节：位重叠、DLC 越界、重复 ID、悬空节点——一个都不放过。

整个工具**离线单机、免安装**，双击即用。你的矩阵，从不离开你的电脑。

## ✨ 它能做什么

| | 功能 | 一句话说明 |
|---|---|---|
| 📝 | **DBC 编辑** | 报文 / 信号双表联动，双击即改，60 步撤销重做兜底 |
| 📊 | **Excel 台账** | `Messages` + `Signals` 双工作表导入导出，可合并进当前网络或整体替换 |
| 🔄 | **ARXML 互转** | AUTOSAR Classic 4.0.3 ~ 19.11.0，换算、单位、值表、符号性、注释全保留 |
| 🛡️ | **矩阵校验** | 位重叠（Intel/Motorola）、DLC 越界、重复 ID、悬空节点、复用器异常……保存前先体检 |
| 📋 | **剪贴板协作** | 报文 / 信号复制粘贴跨实例可用，支持多选批量删除 |
| 🔍 | **实时筛选** | 按 ID / 名称 / 节点 / 信号名过滤，大矩阵里一秒锁定目标 |

## 🔄 数据怎么流

```mermaid
flowchart LR
    DBC["📄 .dbc<br/>Vector 格式"] <--> S[[DBCStudio Lite]]
    XLS["📊 .xlsx<br/>Excel 台账"] <-- 合并/替换 --> S
    ARX["🕸️ .arxml<br/>AUTOSAR Classic"] <--> S
    S -- 保存前 --> V{"🛡️ 一致性校验"}
    V -- 通过 --> OK["✅ 原子写盘"]
    V -- 发现问题 --> LIST["📋 问题清单"]
```

三种格式共用同一套数据模型，转出去再转回来，报文数、信号数、换算系数一个不少（回归测试每天盯着这事）。

## 🚀 快速开始

### Windows 便携版（推荐）

把内嵌运行时（Python 3.11 + PyQt5 + openpyxl）放入仓库根目录的 `runtime/`，然后：

```text
双击 启动DBCStudioLite.bat
```

也可以把 `.dbc` / `.arxml` 直接**拖到 bat 图标上**，一步打开。

### 从源码运行

```bash
pip install -r app/requirements.txt
python app/run.py                        # 启动空白工程
python app/run.py app/examples/demo.dbc  # 打开示例矩阵
```

## 🧪 它靠谱吗

- **18 项回归测试**覆盖 DBC / Excel / ARXML 三线往返、异常输入、原子写盘与性能基准，GitHub Actions 每次推送自动跑一遍（顶部徽章就是成绩单）
- DBC / ARXML / Excel **保存均为原子写**：先写临时文件再替换，断电也不毁原文件
- 手动跑测试：`python -m unittest discover -s tests -v`
- 详细的功能边界与已知限制见 [app/README.md](app/README.md)，版本演进见 [CHANGELOG.md](CHANGELOG.md)

## 📁 目录速览

```text
DBCStudioLite/
├── 启动DBCStudioLite.bat    # Windows 便携版入口
├── runtime/                 # 内嵌运行时（不入库）
├── app/                     # 全部源码，入口 run.py
│   ├── dbc_model.py         #   三种格式共用的数据模型
│   ├── dbc_parser.py        #   DBC 解析与序列化
│   ├── arxml_io.py          #   AUTOSAR ARXML 读写
│   ├── excel_io.py          #   Excel 读写与合并
│   ├── validate.py          #   矩阵一致性校验
│   └── examples/demo.dbc    #   示例矩阵
└── tests/                   # 回归测试（往返、校验、性能）
```

## 🗺️ 路线图

- [x] v1.0.0 —— 原始基线：DBC / Excel / ARXML 三线打通
- [x] v1.1.0 —— 性能索引、原子保存、矩阵校验、系统剪贴板、CI
- [ ] 对接 Vector / DaVinci 等第三方工具链实测
- [ ] 撤销重做改增量命令，大矩阵更省内存

## 🙏 致谢

灵感与功能对标来自「古德曼汽车工业」公众号介绍的 DBCStudio。本项目为其理念的开源轻量实现，与原作相互独立。

---

<div align="center">
<sub>用 Python 和一点耐心，把矩阵还给工程师。</sub>
</div>
