# TransferData2 — 多任务批量同步发布框架

> 创建时间：2026-05-09 | 最后更新：2026-08-20

## 📋 概述

TransferData2 是一个从 **Excel 配置文件 → DTStack 发布包** 的一站式生成框架，涵盖数据同步任务、SQL 任务和虚节点任务的批量处理。

与 TransferData（单任务、多步骤手动）不同，TransferData2 支持：
- 一个 Excel 配置多个任务
- 自动匹配数据源
- 新旧格式兼容
- 一键生成可发布的 DTStack 导入包

---

## 🏗️ 架构总览

```
TransferData2/
├── 📄 OVERVIEW.md                        # 本文档
├── 📂 输入文件/                           # 本地输入文件
│   ├── publicService_info.xlsx          # ★ 统一配置文件（优先，4 Sheet 合一）
│   │   ├── 1-数栈初始化                  # 公共参数（替代 public_info.xlsx）
│   │   ├── 2-数据源初始化                # 数据源（替代 dataSource_info.xlsx）
│   │   ├── 3-任务列表清单                # 调度依赖（替代 taskSchedule_info.xlsx）
│   │   └── 4-任务脚本清单                # 任务脚本（替代 task_info.xlsx）
│   ├── dataSource_info.xlsx             # 数据源配置（回退）
│   ├── task_info.xlsx                   # 任务配置（回退）
│   ├── taskSchedule_info.xlsx           # 调度依赖配置（回退）
│   └── public_info.xlsx                 # 全局公共参数（回退）
│
├── 📂 AssembleSyncJson/                  # 🔧 技能1：数据同步 + 虚节点任务生成
│   ├── SKILL.md
│   ├── scripts/generate_config.py       # 主脚本
│   ├── references/
│   │   ├── schedule_info.json           # 调度类型模板
│   │   ├── task_type.xlsx               # 任务类型映射表
│   │   ├── virtual_node_template.json   # 虚节点/数据同步 wrapper 底座
│   │   └── model/                       # 数据源读写模板（9 种，随机组合）
│   │       ├── mysql2mysql.json         #   → mysqlreader / mysqlwriter
│   │       ├── hive2hive.json           #   → hdfsreader / hdfswriter
│   │       ├── postgre2postgre.json     #   → postgresqlreader / postgresqlwriter
│   │       ├── gaussdb2gaussdb.json     #   → postgresqlreader / postgresqlwriter
│   │       ├── oracle2oracle.json       #   → oraclereader / oraclewriter
│   │       ├── sqlserver2sqlserver.json #   → sqlserverreader / sqlserverwriter
│   │       ├── clickhouse2clickhouse.json # → clickhousereader / clickhousewriter
│   │       ├── doris2doris.json         #   → dorisreader / doriswriter
│   │       └── starrocks2starrocks.json #   → starrocksreader / starrockswriter
│   └── resoult/                         # 输出目录
│
├── 📂 AssembleScriptJson/                # 🔧 技能2：SQL 任务生成
│   ├── SKILL.md
│   ├── scripts/generate_sql_config.py   # 主脚本
│   ├── references/
│   │   ├── test_sparksql.json           # SparkSql 任务模板
│   │   ├── test_hivesql.json            # HiveSql 任务模板
│   │   ├── test_python.json             # Python 任务模板
│   │   ├── test_shell.json              # Shell 任务模板
│   │   ├── schedule_info.json           # 调度类型模板
│   │   └── task_type.xlsx               # 任务类型映射表
│   └── resoult/                         # 输出目录
│
├── 📂 AssembleSyncReleasePackage/        # 🔧 技能3：发布包组装
│   ├── SKILL.md
│   ├── scripts/assemble_sync_package.py  # 主脚本
│   ├── references/
│   │   ├── package.json                 # 包结构模板
│   │   ├── task_catalogue.json          # 目录树模板
│   │   ├── task.xls                     # Excel 结构参考
│   │   └── tasks/                       # 参考任务 JSON
│   └── resoult/
│
├── 📂 scripts/
│   ├── run_transfer_data2.py            # 🎯 统一入口（自动分类+调度）
│   └── public_service_reader.py         # 📋 统一读取模块
│
├── 📂 adapter/                           # 🔌 适配层（外部中台迁移入口）
│   ├── canonical_model.py               # 平台无关中间表示 (IR)
│   ├── excel_generator.py               # IR → publicService_info.xlsx
│   ├── integration_test.py              # 集成测试
│   └── adapters/
│       ├── dataworks_adapter.py         # DataWorks → IR 适配器
│       └── dolphinscheduler_adapter.py  # 海豚调度 → IR 适配器（SHELL/PYTHON 脚本取 rawScript/pythonScript 字段）
│
└── 📂 生成案例/                          # 示例发布包
```

---

## 🗺️ 完整数据流

```
                             ┌──────────────────────────────────────────┐
                             │           输入文件（本地优先）              │
                             ├──────────────────────────────────────────┤
                             │  📊 publicService_info.xlsx ★ 优先 │
                             │     统一配置（4 Sheet 合一）         │
                             │     ├── 1-数栈初始化 → public_info   │
                             │     ├── 2-数据源初始化 → dataSource  │
                             │     ├── 3-任务列表清单 → schedule    │
                             │     └── 4-任务脚本清单 → task_info   │
                             │                                      │
                             │  📊 以下为回退文件（独立 Excel）     │
                             │  📊 dataSource_info.xlsx            │
                             │     ├── zy_test_MYSQL  (mysql, type=1)  │
                             │     └── zy_test_HADOOP (hdfs, type=45)  │
                             │                                          │
                             │  📊 task_info.xlsx                      │
                             │     ├── mysql2hive_01  (新格式 11列)      │
                             │     ├── mysql2hive_02  (旧格式 9列)       │
                             │     └── test_sparksql  (SQL key-value)   │
                             │                                          │
                             │  📊 taskSchedule_info.xlsx              │
                             │     ├── root (虚节点, 无依赖)             │
                             │     ├── mysql2hive_01 (天调度, 依赖root)  │
                             │     ├── mysql2hive_02 (小时调度, 依赖root)│
                             │     └── test_sparksql (天调度, 双依赖)    │
                             │                                          │
                             │  📊 public_info.xlsx                    │
                             │     ├── tenantId=10719                  │
                             │     ├── projectId=695                   │
                             │     ├── nodePid=33357                   │
                             │     └── yarnResourceName=saas           │
                             └──────────────────────────────────────────┘
                                                   │
                                                   ▼
                    ┌──────────────────────────────────────────┐
                    │  🎯 run_transfer_data2.py (统一入口)      │
                    ├──────────────────────────────────────────┤
                    │  1. 读取 taskSchedule_info.xlsx           │
                    │  2. 按任务类型分类:                       │
                    │     虚节点/数据同步 → AssembleSyncJson    │
                    │     SparkSql/HiveSql 等 → AssembleScriptJson│
                    │  3. 依次调用对应技能                       │
                    │  4. 最后组装发布包                        │
                    └──────────────────────────────────────────┘
                            │                      │
                    ┌───────┘                      └───────┐
                    ▼                                      ▼
         ┌──────────────────┐          ┌──────────────────┐
         │ 🔧 AssembleSync  │          │ 🔧 AssembleScript│
         │    Json          │          │    Json          │
         ├──────────────────┤          ├──────────────────┤
         │ 只处理:          │          │ 只处理:          │
         │ 虚节点 + 数据同步 │          │ SparkSql/HiveSql│
         │                  │          │ Python/Shell 等 │
         │                  │          │ 脚本类型任务     │
         │ 1. 读取全部Excel  │          │                  │
         │ 2. 匹配数据源     │          │ 1. 读取 Excel    │
         │ 3. 字段映射       │          │ 2. 识别 SQL 任务 │
         │ 4. 构建 parser    │          │    (新旧双格式)  │
         │ 5. 构建 job       │          │ 3. 动态数据库名   │
         │ 6. Base64编码     │          │ 4. 拼接 taskParams│
         │ 7. 调度依赖       │          │ 5. 构建调度依赖  │
         │ (跳过SQL任务)     │          │                  │
         │                  │          │                  │
         │ 📤 输出:          │          │ 📤 输出:          │
         │   root.json       │          │   test_sparksql   │
         │   mysql2hive_01   │          │   .json           │
         │   mysql2hive_02   │          │                  │
         └──────────────────┘          └──────────────────┘
                    │                              │
                    └──────────────┬───────────────┘
                                   │ (合并两个 resoult/ 目录)
                                   ▼
                    ┌──────────────────────────────┐
                    │ 🔧 AssembleSyncReleasePackage│
                    ├──────────────────────────────┤
                    │                              │
                    │ 1. 汇总两个 resoult/ 所有 JSON │
                    │ 2. 提取数据源信息（去重）       │
                    │ 3. 提取引擎信息（按 schema 去重）│
                    │ 4. 生成 package.json          │
                    │ 5. 生成 task_catalogue.json   │
                    │ 6. 动态生成 task.xls（按拓扑   │
                    │    排序 + 目录层级 + 类型ID）   │
                    │ 7. 复制所有任务到 tasks/       │
                    │ 8. 创建 error.log             │
                    │                              │
                    │ 📤 输出:                      │
                    │   sync_package_YYYYMMDD_HHMMSS│
                    └──────────────────────────────┘
                                   │
                                   ▼
                    ┌──────────────────────────────┐
                    │       📤 导入 DTStack 平台     │
                    └──────────────────────────────┘
```

---

## 📥 输入文件详解

> **★ 推荐**：所有配置优先从 `publicService_info.xlsx`（4 Sheet 合一）统一读取。独立 Excel 文件保留作为回退兼容。

### publicService_info.xlsx — 统一配置文件（优先）

4 个 Sheet 合一，替代原有的 4 个独立 Excel。所有脚本和 `run_transfer_data2.py` 优先读取此文件。

#### Sheet 1: 1-数栈初始化（替代 public_info.xlsx）

表格结构（第 1 行表头，第 2 行取值）：

| tenantId | projectId | nodePid | yarnResourceName |
|----------|-----------|---------|------------------|
| 10719 | 695 | 33357 | saas |

#### Sheet 2: 2-数据源初始化（替代 dataSource_info.xlsx）

| 数据源名称 | 数据源类型 | 内容 |
|-----------|-----------|------|
| zy_test_MYSQL | mysql | JSON（含 jdbc, username, dtCenterSourceId 等） |
| zy_test_HADOOP | hdfs | JSON（含 jdbc, path, hadoopConfig 等） |

数据源详情以 JSON 字符串存储在「内容」列，字段与原 `dataSource_info.xlsx` 的 sheet 内 key-value 一一对应。

#### Sheet 3: 3-任务列表清单（替代 taskSchedule_info.xlsx）

与原 `taskSchedule_info.xlsx` 结构完全一致：

| 任务名称 | 任务类型 | 上游依赖 | 调度时间 | 调度类型 |
|----------|----------|----------|----------|----------|
| root | 虚节点 | 无 | 00:00 | 天 |
| mysql2hive_01 | 数据同步 | root | 01:30 | 天 |
| mysql2hive_02 | 数据同步 | root | 1 | 小时 |
| test_sparksql | SparkSql | mysql2hive_01,mysql2hive_02 | 05:00 | 天 |

#### Sheet 4: 4-任务脚本清单（替代 task_info.xlsx）

| 任务名称 | 目标项目 | 脚本内容 |
|----------|---------|----------|
| mysql2hive_01 | zy_test | JSON（fields 数组 + 分区字段） |
| mysql2hive_02 | zy_test | JSON（fields 数组 + 分区字段） |
| test_sparksql | zy_test | JSON（sqlText + taskParams） |

**数据同步任务 JSON**：`{"fields": [{...11列/9列字段映射...}], "分区字段": {...}}`

**SQL 任务 JSON**：`{"sqlText": "...", "taskParams": "..."}`

---

### dataSource_info.xlsx — 数据源配置（回退）

包含三种 sheet 类型：

#### 🆕 新格式（数据同步任务，11 列）

**识别条件**：表头含 `源名称` 列

| 列 | 字段名 | 说明 | mysql2hive_01 示例 |
|----|--------|------|-------------------|
| 0 | 源名称 | 源数据源名称 → 匹配 dataSource_info 的 sheet 名 | `zy_test_MYSQL` |
| 1 | 源表类型 | 源数据源类型 | `mysql` |
| 2 | 源表表名 | 源数据库表名 | `students` |
| 3 | 源表字段 | 源字段名 | `age` |
| 4 | 源表字段类型 | 源字段类型 | `int` |
| 5 | 是否映射 | `是`=建立关联, `否`=忽略 | `是` |
| 6 | 目标名称 | 目标数据源名称 → 匹配 dataSource_info 的 sheet 名 | `zy_test_HADOOP` |
| 7 | 目标表类型 | 目标数据源类型 | `hdfs` |
| 8 | 目标表表名 | 目标表名（Hive） | `students` |
| 9 | 目标表字段 | 目标字段名 | `id` |
| 10 | 目标表字段类型 | 目标字段类型 | `int` |

**数据源匹配规则**：
- 优先用 `源名称`/`目标名称` 调用 `get_source_by_name()` 匹配 dataSource_info 的 **sheet 名** 或 **dataSourceName** 字段
- 若无名称（旧格式），回退到按 `源表类型`/`目标表类型`（`mysql`/`hdfs`）进行类型匹配

#### 🔙 旧格式（数据同步任务，9 列，向后兼容）

| 列 | 字段名 | 说明 |
|----|--------|------|
| 0 | 源表表名 | `student_sex` |
| 1 | 源表类型 | `mysql` → 类型匹配 |
| 2–4 | … | … |
| 5 | 目标表表名 | `students_zwq` |
| 6 | 目标表类型 | `hdfs` → 类型匹配 |
| 7–8 | … | … |

#### 📝 SQL 任务格式（双格式兼容）

**格式一（key-value，推荐）**：首行第一列为 `sqlText`

| 行 | 列0 | 列1 |
|----|-----|-----|
| 0 | `sqlText` | SQL 语句 |
| 1 | `taskParams` | 自定义参数（直接追加到默认值后） |

**示例**（test_sparksql）：
```
Row 0: ['sqlText', 'select * from students']
Row 1: ['taskParams', 'spark.executor.cores=2\nspark.executor.memory=2g']
```

**格式二（多行拼接，兼容旧版）**：首行以 SQL 关键字或注释开头（`--`, `SELECT`, `INSERT`, `CREATE` 等），按行拼接为完整 SQL。

#### 分区字段行

所有数据同步 sheet 的末行，第一列为 `分区字段`：

```
['分区字段', 'zy_test_HADOOP', 'hdfs', 'students', 'pt', 'string']
                ↑目标名称       ↑类型   ↑表名      ↑分区名 ↑分区类型
```

### 3. taskSchedule_info.xlsx — 调度依赖配置

| 列 | 字段名 | 说明 |
|----|--------|------|
| 0 | 任务名称 | 对应 task_info 的 sheet 名 |
| 1 | 任务类型 | `虚节点` / `数据同步` / `SparkSql` / `HiveSql` / `Python` / `Shell` 等 |
| 2 | 上游依赖 | `无` / `root` / `task1,task2`（多依赖逗号分隔） |
| 3 | 调度时间 | `00:00` / `01:30` / `1hour` |
| 4 | 调度类型 | `天` / `小时` / `周` / `月` / `分钟` / `cron` |

**当前任务调度表**：

| 任务名称 | 任务类型 | 上游依赖 | 调度时间 | 调度类型 |
|----------|----------|----------|----------|----------|
| root | 虚节点 | 无 | 00:00 | 天 |
| mysql2hive_01 | 数据同步 | root | 01:30 | 天 |
| mysql2hive_02 | 数据同步 | root | 1hour | 小时 |
| test_sparksql | SparkSql | mysql2hive_01,mysql2hive_02 | 05:00 | 天 |

### 4. public_info.xlsx — 公共全局参数

| Key | Value | 注入位置 |
|-----|-------|----------|
| tenantId | `10719` | `taskInfo.tenantId` |
| projectId | `695` | `taskInfo.projectId` |
| nodePid | `33357` | `taskInfo.nodePid` |
| yarnResourceName | `saas` | `taskInfo.yarnResourceName` |

**加载机制**：`PublicInfoConfig.load_from_excel()` 读取所有 key-value → `self.config.update(public_info.to_dict())`，新增行自动注入无需改动代码。

---

## 🔧 技能模块详解

### 技能1：AssembleSyncJson — 数据同步 + 虚节点

**定位**：处理所有 **数据同步任务**（多数据源随机组合）和 **虚节点任务**，生成完整的 DTStack 任务 JSON。**SQL 任务已独立至 AssembleScriptJson，本技能不再处理。**

**支持的数据源（9 种，任意组合）**：MySQL、Hive/HDFS、PostgreSQL、GaussDB、Oracle、SQLServer、ClickHouse、Doris、StarRocks。

**处理流程**：

```
Excel 读取
  ├── dataSource_info.xlsx → DataSourceConfig（按 sheet 名/type 索引）
  ├── task_info.xlsx       → TaskInfo（新旧格式自动检测）
  ├── taskSchedule_info.xlsx → TaskScheduleConfig
  └── public_info.xlsx     → PublicInfoConfig → self.config

逐任务生成：
  ├── 虚节点 → build_virtual_node_config()
  │     └── sqlText='', taskType=虚节点ID, yarnResourceName=来自 public_info
  │
  ├── 数据同步 → build_task_config()
  │     ├── _build_parser_config()
  │     │   ├── 名称优先 → get_source_by_name(source_name)
  │     │   ├── 类型回退 → get_source_by_type(source_type)
  │     │   ├── _build_source_map() → 源表 columns + partition
  │     │   ├── _build_target_map() → 目标表 columns + partition
  │     │   └── _build_keymap() → 字段映射（is_mapped=是）
  │     ├── _build_job_config() → 按源/目标类型动态组装 reader + writer
  │     │   ├── _normalize_ds_type() → 类型归一化（hdfs→hive 等）
  │     │   ├── _build_reader_side() → 从 model/ 取源类型 reader 模板
  │     │   ├── _build_writer_side() → 从 model/ 取目标类型 writer 模板
  │     │   └── _fill_datasource_fields() → 用 Sheet2 真实值填充模板
  │     ├── Base64编码 → sqlText
  │     ├── _build_task_task_info() → 调度依赖
  │     └── _build_schedule_conf() → 调度策略
  │
  └── SQL任务 → 跳过，交由 AssembleScriptJson 处理

输出到 resoult/：
  ├── root.json
  ├── mysql2hive_01.json
  └── mysql2hive_02.json
```

**多数据源组装机制**：

```
references/model/{源}2{目标}.json 提供 reader/writer 结构骨架
  → load_model_templates() 建立 reader_registry / writer_registry
  → _normalize_ds_type() 归一化源/目标类型
  → 按源类型取 reader 模板 + 按目标类型取 writer 模板
  → _fill_datasource_fields() 用 Sheet2 数据源真实连接信息覆盖（column/connection/schema/特有字段）
```

**关键技术点**：

| 特性 | 实现 |
|------|------|
| 数据源匹配 | `get_source_by_name()` 优先（sheet名/dataSourceName），`get_source_by_type()` 回退 |
| 多数据源读写 | 按源/目标类型从 `references/model/` 动态组装 reader/writer |
| 类型归一化 | `_normalize_ds_type()`：hdfs→hive、postgres/postgre/pg→postgresql、gauss→gaussdb |
| 特有字段 | hive 的 path/defaultFS/hadoopConfig、doris/starrocks 的 feNodes/database/url 从 Sheet2 raw 覆盖 |
| 新旧格式兼容 | 检测表头是否有 `源名称` 列自动切换解析模式 |
| 分区字段 | 根据 dataSource_info 中实际类型（mysql/hdfs）判断是否添加 partition |
| 字段映射 | `是否映射=是` → 加入 keymap，同行对应 source/target |
| 调度模板 | 加载 schedule_info.json，根据调度类型匹配对应模板 |

---

### 技能2：AssembleScriptJson — 脚本任务

**定位**：专门处理 **脚本类型任务**（SparkSql、HiveSql、Python、Shell 等），生成 DTStack 脚本任务 JSON。

**处理流程**：

```
Excel 读取
  ├── task_info.xlsx       → SqlTaskInfo（只处理 SQL 格式 sheet）
  ├── taskSchedule_info.xlsx → 调度配置
  ├── dataSource_info.xlsx → chosenDatabase 自动推导
  └── public_info.xlsx     → 公共参数

SQL sheet 格式检测（双格式兼容）：
  ├── 新格式（key-value）: 首行 col0='sqlText' → col1 为 SQL 内容
  │                       次行 col0='taskParams' → col1 为自定义参数
  └── 旧格式（多行拼接）: 首行以 SQL 关键字/注释开头 → 逐行拼接

逐任务生成 → build_sql_task_config()：
  ├── sqlText = Excel 内容（明文，不做 Base64 编码）
  ├── taskParams = 默认引擎参数 + '\n' + Excel 自定义参数
  ├── chosenDatabase = 从 Sheet2 数据源中找 hive/hdfs 类型（归一化匹配）的 jdbc URL 末尾 schema 自动提取（SparkSql/HiveSql 都走；找不到兜底 zy_test）
  ├── componentVersion = 来自 test_sparksql.json 模板（固定 '3.2'）
  ├── scheduleConf = 根据调度类型生成
  └── taskTaskInfo = 调度依赖（projectAlias 取「依赖任务」在 Sheet4 的目标项目）

跳过非 SQL 任务（数据同步、虚节点）
```

**默认 taskParams 模板**（按任务类型）：

| 任务类型 | 默认参数 |
|----------|----------|
| SparkSql | spark.driver.cores, spark.executor.memory, spark.sql.shuffle.partitions 等 |
| HiveSql | hiveconf:mapreduce.job.name, hiveconf:mapreduce.job.queuename, hivevar 等 |
| Python/Shell | worker.memory, worker.cores, worker.num, exclusive 等 |

**自定义 taskParams 追加规则**：
- Excel 新格式中的 `taskParams` 行内容以 `\n` 追加在默认参数之后
- 无 `## 自定义参数` 等额外标题，直接追加
- Excel 单元格中的 `\n` 换行符被正确保留

---

### 技能3：AssembleSyncReleasePackage — 发布包组装

**定位**：汇总 AssembleSyncJson 和 AssembleScriptJson 两个技能生成的所有任务 JSON，组装成 DTStack 可直接导入的发布包。

**处理流程**：

```
1. 扫描两个 resoult/ 目录的所有 *.json（合并去重）
   ├── AssembleSyncJson/resoult/ → root.json, mysql2hive_01.json, mysql2hive_02.json
   └── AssembleScriptJson/resoult/ → test_sparksql.json

2. 解析所有任务的 sqlText 中的 parser.job 配置
   ├── 提取 dataSourceName + dataSourceType（去重）
   └── 提取 schema 信息

3. 生成 package.json
   ├── dataSourceList → 所有数据源（合并去重）
   ├── engineList → 引擎 + schema
   └── packageName, createTime 等元信息

4. 生成 task_catalogue.json
   └── 目录树结构（周期任务 → 任务开发 → 测试）

5. 动态生成 task.xls（按上游依赖拓扑排序 + MySQL 目录层级 + TASK_TYPE_MAP 类型 ID）

6. 复制所有任务 JSON → tasks/ 目录

7. 创建空 error.log

输出到 Windows Desktop（如不可达则回退到 TransferData2/ 目录）：
  C:/Users/67461/Desktop/sync_package_YYYYMMDD_HHMMSS/
```

---

## 🔌 适配层（Adapter Layer）— 外部中台迁移

### 定位

适配层用于将 **其他数据中台的任务**（如 DataWorks、DolphinScheduler、DataArts）迁移到 DTStack 数栈。核心思想是引入平台无关的中间表示（Canonical IR），隔离源平台差异。

**职责边界**：适配器**只解析任务脚本 + 任务调度**（对应 publicService_info 的 Sheet3 任务列表、Sheet4 任务脚本）。**数栈初始化（Sheet1）、数据源（Sheet2）和任务的目标项目（Sheet4「目标项目」列）从目标端 DTStack 获取**，适配器不生成——源平台导出里本就不含目标环境的连接信息（只有数字 ID 引用），目标项目名也属于目标端平台的归属信息。

### 双入口架构

```
入口 A: Web UI 手动配置          入口 B: Web UI 外部中台导入
  (4 Tab 表单 + MySQL 拉取)       (上传 DataWorks/海豚导出 JSON)
        │                              │
        │ POST /api/generate           │ POST /api/migrate
        │                              ▼
        │                     Adapter.convert() → CanonicalProject (IR)
        │                              │
        │                              ▼
        │                     ir_to_state() → 前端 STATE（仅任务调度+脚本）
        │                              │
        └──────────────┬───────────────┘
                       ▼
            前端 STATE（4 Tab 表格）
                │  ← Tab1 数栈初始化 / Tab2 数据源 / 目标项目 从目标端获取后填充
                ▼
            POST /api/generate → 统一 publicService_info.xlsx
                │
                ▼
                流水线 (3 Skill)
```

**Web UI 集成说明**：适配层已接入 Web UI——Header 的「外部中台导入」按钮上传源平台导出 JSON，后端 `/api/migrate` 自动识别平台（dolphinscheduler/dataworks），调用对应适配器转成 IR，再经 `ir_to_state()` 映射为前端 STATE 格式直接填充 Tab3（任务调度）/ Tab4（任务脚本）。用户补 Tab1/Tab2/目标项目后，走原有「生成发布包」流程。无需再手动运行适配器命令行。

### 适配层三步流程

#### ① DataWorksAdapter — 平台 → IR

```python
adapter = DataWorksAdapter()
project = adapter.convert(dataworks_export_json)
```

**任务类型映射**：

| DataWorks 类型 | DTStack 类型 | format |
|---------------|-------------|--------|
| ODPS_SQL / EMR_SPARK / CDH_SPARK / ODPS_MR / HOLOGRES_SQL | SparkSql | sql |
| EMR_HIVE | HiveSql | sql |
| DIDE_SHELL | Shell | sql |
| DIDE_PYTHON / DIDE_PYTHON2 | Python | sql |
| DI（数据集成） | 数据同步 | data_sync |
| VIRTUAL | 虚节点 | virtual_node |

**核心转换**：
- 调度：解析 DataWorks Quartz cron（7 段）→ DTStack 简化调度（天/周/月/小时/分钟）
- 依赖：`UpstreamTaskId` / `DependentNodeIdList` → 任务名列表
- DI 任务：解析 reader/writer/column → 字段映射
- 过滤：跳过冻结/手动任务（SchedulerType=1/2）

#### ①b DolphinSchedulerAdapter — 海豚调度 → IR

```python
adapter = DolphinSchedulerAdapter()
project = adapter.convert(dolphinscheduler_export_json)
```

**任务类型映射**：

| 海豚 taskType | 条件 | DTStack 类型 | format |
|--------------|------|-------------|--------|
| SQL | type=HIVE | HiveSql | sql |
| SQL | type=MYSQL/SPARK/其他 | SparkSql | sql |
| SQOOP | — | 数据同步 | data_sync |
| SHELL | — | Shell | sql |
| PYTHON | — | Python | sql |
| SPARK / FLINK | — | SparkSql | sql |
| 未知 | — | 虚节点（告警兜底） | virtual_node |

**核心转换**：
- 依赖：`preTaskCode→postTaskCode`（`preTaskCode=0` 表示 DAG 起点，无依赖）
- 调度：解析 `schedule.crontab`（Quartz 7 段）→ DTStack 简化调度（天/周/月/小时/分钟，如 `0 0 0 * * ? *` → 每天 00:00）
- SQOOP → 数据同步：从 `sourceParams`（srcTable/srcColumns/mapColumnHive 类型映射）提取字段映射，从 `targetParams`（hiveDatabase/hiveTable/hivePartitionKey）提取目标表与分区字段
- 字段映射的源/目标数据源名称留空（仅保留类型），由目标端数据源按类型关联

#### ② Canonical Model — 平台无关 IR

```python
CanonicalProject
├── GlobalConfig       → Sheet1 数栈初始化（适配器留空，从目标端获取）
├── DataSourceDef[]    → Sheet2 数据源初始化（适配器留空，从目标端获取）
└── TaskDef[]          → Sheet3+4（适配器核心产出）
    ├── ScheduleDef / dependencies[]
    ├── DataSyncContent (fields + 分区字段)
    ├── SqlContent (sqlText + taskParams)
    ├── is_virtual (虚节点)
    └── target_project（留空，从目标端获取）
```

#### ③ ExcelGenerator — IR → Excel

```python
ir_to_excel(project, '输入文件/xxx_publicService_info.xlsx')
```

生成标准 4 Sheet Excel：Sheet3（任务调度）、Sheet4（任务脚本）由适配器填充；Sheet1（数栈初始化）、Sheet2（数据源）及 Sheet4 的「目标项目」列留空，待从目标端获取后填充。`verify_excel_readable()` 用 PublicServiceReader 回读校验（Sheet1/2 为空仅警告，Sheet3/4 为空才失败）。

### 适配层价值

| 能力 | 说明 |
|------|------|
| 扩展性 | 新增中台只需写一个 `xxx_adapter.py`（实现 `convert() → CanonicalProject`） |
| 解耦 | IR 隔离源平台差异，ExcelGenerator 和后续流水线零改动 |
| 复用 | 与 Web UI 共享同一 Excel → 流水线链路 |
| 可验证 | 回读校验保证迁移数据完整 |

当前已落地 **DataWorks**、**DolphinScheduler** 两个适配器，可扩展 DataArts、EasyData 等。

---

## 📤 输出产物

### resoult/ 输出（技能1+2）

```
AssembleSyncJson/resoult/
├── root.json                # 虚节点（根节点，sqlText 为空）
├── mysql2hive_01.json       # students → students（新格式，名称匹配）
└── mysql2hive_02.json       # student_sex → students_zwq（旧格式，类型匹配）

AssembleScriptJson/resoult/
└── test_sparksql.json       # SQL 任务（sqlText 明文，不做 Base64 编码）
```

### 发布包输出（技能3）

```
C:/Users/67461/Desktop/sync_package_20260524_123820/
├── package.json              # 包配置（dataSourceList 合并去重）
├── task_catalogue.json       # 任务目录层级
├── task.xls                  # 动态生成（拓扑排序 + 目录层级 + 类型 ID）
├── error.log                 # 空日志
└── tasks/
    ├── root.json
    ├── mysql2hive_01.json
    ├── mysql2hive_02.json
    └── test_sparksql.json    # 来自 AssembleScriptJson
```

> **注意**：发布包收集 **两个 resoult/ 目录**（AssembleSyncJson + AssembleScriptJson）的所有 JSON，同名文件使用先扫描到的目录中的版本。

### taskInfo 字段对照表

| 字段 | 虚节点 | 数据同步 | 脚本任务 | 来源 |
|------|--------|----------|----------|------|
| name | root | mysql2hive_01 | test_sparksql | sheet 名 |
| taskType | task_type.xlsx 查表 | task_type.xlsx 查表 | task_type.xlsx 查表 | task_type.xlsx |
| sqlText | `''` | Base64(parser+job) | SQL 语句（明文） | Excel / 拼接编码 |
| taskParams | `''` | Flink 默认参数 | 引擎默认+自定义 `\n` 追加 | _get_task_params() |
| chosenDatabase | — | — | 从 Sheet2 数据源 hive/hdfs 类型 jdbc URL 提取（归一化匹配） | Sheet2 数据源 |
| componentVersion | — | — | `'3.2'` | 硬编码 |
| nodePid | | | | public_info |
| projectId | | | | public_info |
| tenantId | | | | public_info |
| yarnResourceName | | | | public_info |
| scheduleConf | | | | taskSchedule_info |
| taskTaskInfo | | | | taskSchedule_info（依赖） |

---

## 🚀 快速执行

### 一键运行（推荐）

`run_transfer_data2.py` 是统一入口，自动读取 `taskSchedule_info.xlsx` 分类任务并调度：

```bash
cd /home/shuofeng/.openclaw/workspace
python3 skills/TransferData2/scripts/run_transfer_data2.py
```

**执行流程**：
1. 读取 `taskSchedule_info.xlsx`，获取所有任务及类型
2. 虚节点/数据同步 → 调用 `AssembleSyncJson/generate_config.py`
3. SparkSql/HiveSql/Python/Shell 等 → 调用 `AssembleScriptJson/generate_sql_config.py`
4. 组装发布包 → 调用 `AssembleSyncReleasePackage/assemble_sync_package.py`

### 分步执行（调试用）

```bash
# 步骤 1: 生成数据同步 + 虚节点任务配置
python3 skills/TransferData2/AssembleSyncJson/scripts/generate_config.py

# 步骤 2: 生成 SQL 任务配置
python3 skills/TransferData2/AssembleScriptJson/scripts/generate_sql_config.py

# 步骤 3: 组装发布包（自动合并两个 resoult/）
python3 skills/TransferData2/AssembleSyncReleasePackage/scripts/assemble_sync_package.py
```

### 输出位置

```
步骤 1 → skills/TransferData2/AssembleSyncJson/resoult/*.json
步骤 2 → skills/TransferData2/AssembleScriptJson/resoult/*.json
步骤 3 → C:/Users/67461/Desktop/sync_package_YYYYMMDD_HHMMSS/
         (如桌面不可达则回退到 TransferData2/ 本身目录)
```

---

## 📐 关键设计决策

### 1. 文件读取优先级

| 文件 | 优先路径 | 回退路径 |
|------|----------|----------|
| publicService_info.xlsx | `输入文件/publicService_info.xlsx` | （统一入口，优先读取） |
| task_info.xlsx | `输入文件/task_info.xlsx` | `C:\...\sync_model\model\task_info.xlsx` |
| public_info.xlsx | `输入文件/public_info.xlsx` | （本地固定） |
| dataSource_info.xlsx | `输入文件/dataSource_info.xlsx` | `C:\...\sync_model\model\dataSource_info.xlsx` |
| taskSchedule_info.xlsx | `输入文件/taskSchedule_info.xlsx` | `C:\...\sync_model\model\taskSchedule_info.xlsx` |

> 所有脚本优先检测 `publicService_info.xlsx` 是否存在，存在则从中统一读取全部配置，不存在则回退到独立 Excel 文件。

### 2. 数据源匹配策略

```
新格式 task_info（含 源名称/目标名称）:
  source_name='zy_test_MYSQL' → get_source_by_name() → dataSource_info sheet 'zy_test_MYSQL'
  target_name='zy_test_HADOOP' → get_source_by_name() → dataSource_info sheet 'zy_test_HADOOP'

旧格式 task_info（无名称列）:
  source_type='mysql' → get_source_by_type('mysql') → dataSource_info 中 type='mysql' 的 sheet
  target_type='hdfs' → get_source_by_type('hdfs') → dataSource_info 中 type='hdfs' 的 sheet
```

### 3. 公共参数注入

`public_info.xlsx` 中的任意 key-value 对在加载时自动注入 `self.config`，任何代码通过 `self.config.get(key, default)` 即可取值，新增参数无需修改加载逻辑。

### 4. 新旧格式兼容

`task_info.xlsx` 的 sheet 格式通过表头自动检测：
- 含 `源名称` → 11 列新格式
- 首行第一列为 `sqlText` → SQL key-value 新格式
- 首行以 SQL 关键字/注释开头 → SQL 旧格式（多行拼接）
- 其他 → 9 列旧格式

### 5. taskParams 处理

| 任务类型 | taskParams 构成 |
|----------|----------------|
| 虚节点 | 空字符串 `''` |
| 数据同步 | Flink 运行方式配置（固定默认值） |
| SQL 任务 | `默认引擎参数 + '\n' + Excel 自定义参数` （新格式支持 taskParams 行自定义追加） |

### 6. 任务调度分工

| 组件 | 职责 |
|------|------|
| `run_transfer_data2.py` | 统一入口，读取 taskSchedule_info 按类型分派 |
| `AssembleSyncJson` | 虚节点 + 数据同步任务（跳过 SQL） |
| `AssembleScriptJson` | 脚本任务（SparkSql/HiveSql/Python/Shell，明文脚本） |
| `AssembleSyncReleasePackage` | 合并两个 resoult/ → 组装发布包 |

---

## 🔗 与 TransferData 的关系

| 维度 | TransferData | TransferData2 |
|------|--------------|---------------|
| 任务数量 | 单任务 | 多任务批量 |
| 配置方式 | 6 步离散执行 | Excel 配置 → 一键生成（run_transfer_data2.py 自动调度） |
| 任务类型 | 数据同步 | 数据同步 + 虚节点 + 脚本（SparkSql/HiveSql/Python/Shell） |
| 输出 | `package_时间戳/` | `sync_package_时间戳/` |
| 数据源配置 | 分步手动 | Excel sheet 自动匹配（名称优先，类型回退） |
| 公共参数 | 硬编码 | public_info.xlsx 动态注入 |
| SQL 处理 | — | AssembleScriptJson 独立处理（明文 SQL，不做 Base64） |

TransferData 主框架：`skills/TransferData/`

---

## 🎯 发布后操作

1. 登录 DTStack 数据开发平台
2. 进入「包管理」或「任务管理」
3. 选择「导入包」
4. 选择生成的 `sync_package_YYYYMMDD_HHMMSS/` 目录
5. 确认导入
6. 在任务列表中查看执行：

| 任务 | 类型 | 执行顺序 | 调度 |
|------|------|----------|------|
| root | 虚节点 | 1 | 每天 00:00 |
| mysql2hive_01 | 数据同步 | 2（依赖 root） | 每天 01:30 |
| mysql2hive_02 | 数据同步 | 2（依赖 root） | 每小时 |
| test_sparksql | SparkSql | 3（依赖 01+02） | 每天 05:00 |

---

*最后更新：2026-08-20*

## CHANGELOG

- **2026-08-20 (v1.4)** 流水线步骤 5 产物整理修复：webui 扫描范围扩展为「项目目录 + 桌面」（`_desktop_dir()` 跨平台检测，与 `OUTPUT_BASE` 一致）；改用 `copytree` 复制避免跨盘 `move` 触发安全删除限制，源目录清理失败仅告警；目标目录已存在时 `.old` 备份
- **2026-08-20 (v1.3)** 脚本内容填充修复：非数据同步任务 sqlText 统一通过 `is_script_format()` 从 Excel Sheet4 加载（修复精确格式任务回退 SELECT 1 占位符）；前端 `buildPayload` 支持脚本类格式，保存 Excel 不再丢失 sqlText
- **2026-08-20 (v1.2)** 发布包与平台可识别包对齐：package.json `dataSourceList` 动态填充（真实数据源名）；task.xls 上游依赖列置空、按工作流内拓扑排序；agentResourceId/allPublish 与模板一致；过滤 Excel 锁文件
- **2026-08-20 (v1.1)** 海豚调度适配器修复：SHELL/PYTHON 脚本从 rawScript/pythonScript 提取；任务格式精确化（Shell/SparkSql 等）；"任务脚本"tab 目标项目从"数栈初始化-项目选择"自动填充
- **2026-08-14** 多任务流程补充 AssembleScriptJson/resoult/ 输入源
