# 变更日志

## 1.1.0

### 新增
- 矩阵一致性校验：信号位重叠（按 Intel / Motorola 字节序展开）、DLC 位越界、重复 ID / 报文名 / 信号名、ID 与 DLC 范围、悬空节点、复用器主信号、Factor=0、范围倒置与值表负键；Ribbon「视图与帮助 → 质量检查 → 校验矩阵」入口。
- 系统剪贴板：复制报文/信号时写入自定义 MIME（完整保真）与可读 TSV 文本，支持跨实例粘贴。
- 多选支持：报文与信号表格支持扩展多选，删除操作一次提交为一个撤销步骤。
- GitHub Actions CI：每次推送与 PR 自动编译并运行回归测试。

### 优化
- `Network` 增加 `frame_id -> Message` 索引，DBC 解析器改用局部索引，消除属性行解析的 O(n²) 扫描。
- 表格刷新改为一次性设置行数 + 关闭重绘，选中行通过 `Qt.UserRole` 绑定数据而非解析显示文本；筛选支持按信号名反查报文。
- 撤销/重做不再重复深拷贝快照。
- 保存 DBC / ARXML / Excel 改为原子写入（临时文件 + `os.replace`），避免写盘中断损坏原文件。

### 修复
- `main_window.py` 补 `QPushButton` 导入并保护 ARXML 导出对话框构造。
- ARXML 往返保真：单位 `DISPLAY-NAME`、线性 COMPU-SCALE 上下限、有符号性、`CAN-CLUSTER-VARIANTS` 层级、`DESC/L-2`。
- DBC 元数据保真：`VAL_TABLE_`、网络级 `BA_`、按属性类型加引号、极小数值格式化。
- DBC `NS_` 段不再被 `BO_TX_BU_` 条目提前截断。
- Excel 值表前导零、合并元数据保留、粘贴报文 ID 污染、表单范围校验、关闭时取消另存为导致窗口无法关闭。

## 1.0.0
- 原始便携版基线：Ribbon 界面、DBC 编辑、节点管理、Excel 导入导出、撤销重做、DBC ↔ AUTOSAR Classic ARXML 双向互转。
