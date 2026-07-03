# Clinical Trial Daily Monitor

Clinical Trial Daily Monitor 是一个 Python 项目，用于跟踪全球及中国相关渠道中最新披露的临床试验登记、审评公示和部分药品公告页面。项目会将抓取到的记录写入 SQLite，并导出以肿瘤方向为主的 XLSX 每日报告。

## 支持的数据源

- ClinicalTrials.gov
  - 公开站点：<https://clinicaltrials.gov/>
  - 程序接口：<https://clinicaltrials.gov/api/v2/studies>
- FDA Drugs@FDA 肿瘤审批页面
  - <https://www.fda.gov/drugs/resources-information-approved-drugs/oncology-cancerhematologic-malignancies-approval-notifications>
  - <https://www.fda.gov/drugs/resources-information-approved-drugs/ongoing-cancer-accelerated-approvals>
  - <https://www.fda.gov/drugs/resources-information-approved-drugs/verified-clinical-benefit-cancer-accelerated-approvals>
  - <https://www.fda.gov/drugs/resources-information-approved-drugs/withdrawn-cancer-accelerated-approvals>
  - <https://www.fda.gov/drugs/resources-information-approved-drugs/other-cancer-accelerated-approvals>
- EU Clinical Trials Information System (CTIS)
  - 公开站点：<https://euclinicaltrials.eu/>
  - 查询接口：<https://euclinicaltrials.eu/ctis-public-api/search>
- China Drug Trials
  - 首页：<https://www.chinadrugtrials.org.cn/index.html>
  - 列表接口：<https://www.chinadrugtrials.org.cn/clinicaltrials.searchlist.dhtml>
- ChiCTR（当前已临时隐藏，不参与默认 `run-all`、`run-source` 与日报汇总）
  - 列表页：<https://www.chictr.org.cn/searchproj.html>
- CDE 优先审评公示
  - 公示页：<https://www.cde.org.cn/main/xxgk/listpage/9f9c74c73e0f8f56a8bfbc646055026d>
  - 列表接口：<https://www.cde.org.cn/main/priority/getPriorityApprovalList>
- CDE 突破性治疗公示
  - 公示页：<https://www.cde.org.cn/main/xxgk/listpage/9f9c74c73e0f8f56a8bfbc646055026d>
  - 列表接口：<https://www.cde.org.cn/main/breakthrough/getBreakthroughCureList>
- NMPA 批准公告
  - 列表页：<https://www.nmpa.gov.cn/zwfw/zwfwpjfbzs/pjfbzsyp/index.html>
- NMPA 创新药相关文章
  - 列表页：<https://www.nmpa.gov.cn/yaopin/index.html>

## 项目功能

1. 从各数据源抓取列表页或 API 响应。
2. 按各来源的公开日期提取新增记录。
3. 将不同来源的数据标准化为统一结构。
4. 在本地保存记录，并可选保存原始抓取内容。
5. 导出每日 XLSX 报告。

## 项目结构

- `src/clinical_monitor/`：应用核心代码，包括数据源适配、导出、存储和配置加载
- `scripts/run_cli.py`：本地运行使用的命令行入口
- `config/`：示例配置和过滤规则
- `tests/`：自动化测试
- `_local/`：默认本地运行产物目录，包括翻译缓存和其他本机运行态文件
- `data/db/clinical_monitor.db`：默认 SQLite 数据库位置
- `data/exports/`：默认 Excel 导出目录
- `data/`：仓库内保留的示例或历史数据目录，其中 `data/exports/` 默认用于日报导出

## 安装

建议使用 Python 3.9 到 3.12。

补充建议：在企业网络或受限环境下，优先使用 Python 3.9.x；若本机同时有 Python 3.14，通常不建议优先选择 3.14 进行本项目安装。

步骤 0：先确认 Python 是否已安装。

PowerShell：

```powershell
python --version
py --version
```

Windows cmd：

```bat
python --version
py --version
```

如果以上命令都不可用，先安装 Python。

公司电脑建议：优先通过公司软件中心安装 Python（通常更符合企业网络和权限策略）。

如果你当前环境可用 `winget`，也可以使用下面命令安装：

PowerShell：

```powershell
winget install -e --id Python.Python.3.12
```

Windows cmd：

```bat
winget install -e --id Python.Python.3.12
```

安装完成后，重新打开终端，再执行一次 `python --version` 或 `py --version` 确认生效。

步骤 1：切换到项目根目录（必须是包含 `pyproject.toml` 和 `setup.py` 的目录）。

PowerShell：

```powershell
Set-Location ".\Clinical-Trial-Daily-Monitor"
```

Windows cmd：

```bat
cd /d ".\Clinical-Trial-Daily-Monitor"
```

如果你当前不在项目目录的父目录，请把上面的相对路径替换为你本机的实际路径。

步骤 2：确认你已经在正确目录。

PowerShell：

```powershell
Get-Location
Get-ChildItem pyproject.toml, setup.py
```

Windows cmd：

```bat
cd
dir pyproject.toml setup.py
```

如果看不到 `pyproject.toml` 和 `setup.py`，请先不要继续执行安装命令。

步骤 3：创建并激活虚拟环境。

```bash
python -m venv .venv
.venv\Scripts\activate
```

步骤 4：安装项目依赖（推荐镜像源方案，适用于公司网络与 Python 3.9）。

```bash
python -m pip install -i https://mirrors.aliyun.com/pypi/simple --trusted-host mirrors.aliyun.com --upgrade pip setuptools wheel
python -m pip install -i https://mirrors.aliyun.com/pypi/simple --trusted-host mirrors.aliyun.com --only-binary=:all: greenlet
python -m pip install -i https://mirrors.aliyun.com/pypi/simple --trusted-host mirrors.aliyun.com -e ".[browser,dev]"
```

说明：第 1 条用于升级安装工具链（pip/setuptools/wheel）；第 2 条用于先安装 greenlet 的二进制包，降低编译失败概率；第 3 条用于安装项目本体及 `browser`、`dev` 依赖。

步骤 4 的安装命令会一并安装 `playwright`、`selenium`、`undetected-chromedriver`。

如果镜像源安装成功，则不需要再执行下面的默认源安装命令。

如果你的网络可稳定访问 `pypi.org`，可使用默认源安装命令：

```bash
python -m pip install --upgrade pip setuptools wheel
python -m pip install --only-binary=:all: greenlet
python -m pip install -e ".[browser,dev]"
```

提示：步骤 4 可能明显变慢（例如下载 `playwright` 的大体积 wheel 文件）。只要终端仍在持续输出进度或日志，通常属于正常现象，建议耐心等待完成。

如果出现 `Connection to pypi.org timed out`，通常是网络访问问题而非命令错误。可重试或改用可访问镜像源后再执行本步骤。

步骤 5（run-all 全量抓取时必选）：安装 Playwright 浏览器运行时。

```bash
python -m playwright install chromium
```

提示：首次下载 Chromium 运行时体积较大，网络较慢时可能需要较长时间，属于正常现象。

补充说明：这一步下载的 Chromium 不仅供 CDE 和 China Drug Trials 的 Playwright 路径使用；当未显式指定 NMPA 浏览器路径、且项目目录内也没有浏览器副本时，NMPA 也会优先尝试复用这份已安装的 Chromium，再回退到系统 Chrome 或 Edge。

说明：如果你计划使用 `python scripts/run_cli.py run-all --date YYYY-MM-DD` 抓取当前默认启用的数据源，步骤 4 和步骤 5 都建议视为必做步骤。否则浏览器型数据源（如 CDE、China Drug Trials、NMPA 相关）会在运行中失败，并在结果里显示 failed。

说明：

- `selenium` 和 `undetected-chromedriver`：用于 NMPA 批准公告抓取。执行 `python -m pip install -e .[browser,dev]` 时会自动安装，一般不需要再单独执行额外的 pip 安装命令。
- 如果要运行 NMPA 批准公告抓取，建议本机安装可用的 Chrome 或 Edge，并保证浏览器版本不要过旧。
- 如果自动识别浏览器失败，可以通过环境变量 `CLINICAL_MONITOR_NMPA_BROWSER_CHANNEL`、`CLINICAL_MONITOR_NMPA_BROWSER_EXECUTABLE` 和 `CLINICAL_MONITOR_NMPA_BROWSER_VERSION_MAIN` 手动指定。

## 安装后验证

完成安装后，建议至少按下面顺序做一次最小验证：

步骤 1：初始化数据库，确认 CLI 和本地路径配置正常：

```bash
python scripts/run_cli.py init-db
```

步骤 2：运行测试，确认基础依赖已安装：

```bash
python -m pytest -q
```

预期结果示例：`78 passed`（具体数字可能随测试变更略有不同）。

步骤 3：如果你安装了浏览器相关依赖，可以额外验证一个浏览器型数据源：

```bash
python scripts/run_cli.py run-source cde --date 2026-05-08
```

说明：ChiCTR 当前已临时从 source registry 中隐藏，因此这里不再提供 `run-source chictr` 的日常验证命令；若后续恢复，会再同步更新本文档。

预期结果示例：`{"status": "completed", "command": "run-source", "source": "cde", "new_count": 9}`（`new_count` 会随当天数据变化）。

如果以上命令能够正常执行，说明项目基础环境通常已经可用。

## 常见安装失败原因与排查

安装命令本身比较标准，但仍有可能因为本机环境、网络或浏览器依赖而失败。常见情况如下：

- Python 版本不符合要求
  - 建议使用 Python 3.9 到 3.12。
  - 如果版本过新或过旧，部分依赖可能无法正确安装。

- 虚拟环境没有正确激活
  - 如果你没有先激活 `.venv`，依赖可能会被安装到系统 Python，而不是项目环境中。
  - Windows 下可重新执行 `.venv\Scripts\activate` 后再安装。

- 在错误目录执行了 `pip install -e`
  - `pip install -e ".[dev]"` 里的 `.` 代表当前目录，如果你不在项目根目录，pip 就会去错误的位置查找 `pyproject.toml` 或 `setup.py`。
  - 看到这种报错时，先确认你是否真的在项目根目录。
    - PowerShell：`Get-Location`、`Get-ChildItem pyproject.toml, setup.py`
    - cmd：`cd`、`dir pyproject.toml setup.py`

常见报错示例：

```text
(.venv) C:\Users\<your-user>> python -m pip install -e ".[dev]"
Obtaining file:///C:/Users/<your-user>
ERROR: file:///C:/Users/<your-user> does not appear to be a Python project: neither 'setup.py' nor 'pyproject.toml' found.
```

- `pip install` 下载失败
  - 常见原因是网络波动、连接超时或下载被拦截。
  - 可以重试一次，先确认网络可正常访问 Python 包下载源。

- Playwright 浏览器运行时未安装
  - 即使 `playwright` Python 包已经安装，若未执行 `python -m playwright install chromium`，CDE 和 China Drug Trials 相关能力仍可能无法运行。

- 本机浏览器兼容问题
  - NMPA 批准公告抓取依赖本机可用的 Chrome 或 Edge。
  - 如果浏览器版本过旧、路径异常，或自动识别失败，运行时可能报错。
  - 可根据需要设置 `CLINICAL_MONITOR_NMPA_BROWSER_CHANNEL`、`CLINICAL_MONITOR_NMPA_BROWSER_EXECUTABLE` 和 `CLINICAL_MONITOR_NMPA_BROWSER_VERSION_MAIN`。

- 目标站点临时不可用或触发反爬
  - 即使本地依赖全部安装成功，某些数据源仍可能因为目标网站限流、反爬验证或临时故障而失败。
  - 这类问题通常不是安装错误，可稍后重试，或先运行不依赖浏览器的其他数据源。

建议排查顺序：

1. 先确认 Python 版本正确。
2. 确认已经激活项目 `.venv`。
3. 重新执行依赖安装命令。
4. 如果你执行 `run-all`，确认已安装 `.[browser,dev]` 并执行过 `python -m playwright install chromium`。
5. 如果是 NMPA 相关问题，再检查本机 Chrome 或 Edge 是否可正常启动。

## 配置

项目主要通过环境变量进行配置。

1. 将 `.env.example` 复制为 `.env`，再根据本机情况调整参数。
2. 查看 `config/sources.example.yaml`，把它当作数据源启用方式的参考样板。
3. 如果需要自定义路径、限速或浏览器设置，可以通过环境变量覆盖默认值。

常用环境变量：

- `CLINICAL_MONITOR_DB_PATH`：SQLite 数据库路径
- `CLINICAL_MONITOR_EXPORT_DIR`：XLSX 等导出目录
- `CLINICAL_MONITOR_REQUEST_DELAY`：全局请求间隔
- `CLINICAL_MONITOR_EXPORT_TRANSLATE_TITLES`：是否启用标题翻译缓存
- `CLINICAL_MONITOR_ENABLE_NMPA_APPROVAL`：是否启用 NMPA 批准公告抓取
- `CLINICAL_MONITOR_NMPA_MAX_WORKERS`：NMPA 相关源在 `run-all` 中的最大并发数，默认 `1`

## 快速开始

按指定公开日期补抓：

```bash
python scripts/run_cli.py run-all --date 2026-05-08
```

如果你想先完成抓取、把日报导出放到后面单独执行，可以使用：

```bash
python scripts/run_cli.py run-all --date 2026-05-08 --skip-export
```

说明：`run-all` 的 JSON 结果现在会额外包含每个数据源的 `fetch_seconds`、`write_seconds`、`total_seconds`，以及整次运行的 `translation_seconds`、`export_seconds`、`total_seconds`，便于判断慢点是在抓取、入库、翻译还是导出阶段。
默认情况下，成功源会省略 `failed_count=0`、`error=null`、空 `fetch_metrics` 这类重复字段；失败源仍会保留完整错误信息。

当前 `run-all` 的调度结构如下：

```mermaid
flowchart LR
  A[run-all] --> B[China lane]
  A --> C[NMPA lane]
  A --> D[Other sources lane]

  B --> B1[china_drug_trials]

  C --> C1[nmpa_approval]
  C --> C2[nmpa_innovation_drug]

  D --> D1[clinicaltrials_gov]
  D --> D2[eu_ctis]
  D --> D3[fda]
  D --> D4[cde]
```

说明：这样拆分的目的不是改变抓取语义，而是把最重的 China 浏览器链、NMPA 浏览器链和其他源分开调度，减少启动和页面预热阶段的资源争抢。

导出日报：

```bash
python scripts/run_cli.py export-daily --date 2026-05-11
```

提示：默认情况下，NMPA 相关抓取会以可见浏览器模式运行，因为该站点对无头模式更容易触发拦截。若需尝试无头模式，可通过设置 `CLINICAL_MONITOR_NMPA_HEADLESS=true` 临时切换。

如果你希望减少手工输入，也可以使用项目根目录下的 `run_monitor_for_date.bat` 进行一键运行。

## 输出文件

默认情况下，项目会把数据库和日报导出文件写入 `data/`，并把翻译缓存等本机运行态文件写入 `_local/`。这些目录都用于保存运行态数据，其中 `_local/` 默认已加入版本控制忽略规则：

- `data/db/clinical_monitor.db`：SQLite 数据库
- `data/exports/`：每日 XLSX 导出结果
- `_local/title_translation_cache.json`：标题翻译本地缓存

当 `run-all` 或其他 CLI 命令发生失败时，程序现在会把失败留痕写入 `_local/failures/`。默认至少包含本次运行的结果 JSON、错误输出文本、退出码文本；对部分数据源还会额外保留最小失败上下文，例如 NMPA 的失败阶段、目标 URL 或页面片段。

当前原始 payload 默认保存在数据库的 `raw_payloads` 表中，不会默认生成单独的 `raw` 文件夹。

这样做是为了把正式数据和导出结果集中放到 `data/`，同时把更偏本机、临时性的运行态文件留在 `_local/`。日常使用时，除非你有非常明确的协作需要，一般不应提交这些运行态文件。

## 过滤与导出行为

- 日报中包含 `source_subtype` 字段，用于区分 CDE 优先审评、突破性治疗等细分类别。
- 默认只导出肿瘤相关记录，可通过 `CLINICAL_MONITOR_EXPORT_ONCOLOGY_ONLY=false` 关闭。
- 默认只保留药企申办方记录，可通过 `CLINICAL_MONITOR_EXPORT_PHARMA_SPONSOR_ONLY=false` 关闭。
- 默认排除等效性试验，可通过 `CLINICAL_MONITOR_EXPORT_EXCLUDE_EQUIVALENCE_TRIALS=false` 关闭。
- 默认排除中药/中成药/TCM 相关记录，可通过 `CLINICAL_MONITOR_EXPORT_EXCLUDE_TRADITIONAL_CHINESE_MEDICINE=false` 关闭。
- 对英文标题来源，可在 `CLINICAL_MONITOR_EXPORT_TRANSLATE_TITLES=true` 时生成 `title_zh_cn` 字段并使用本地翻译缓存。

## 浏览器相关数据源

部分数据源依赖浏览器自动化或浏览器上下文请求。

- China Drug Trials 和 CDE 可使用 Playwright 支持的请求方式。
- ChiCTR 当前已临时从默认运行链路中隐藏，不参与 `run-all`、`run-source` 和每日汇总。
- 隐藏原因：当前站点在本机环境下会在正常页、阿里云 WAF 滑动验证页和 405 之间漂移，尚不满足稳定自动抓取要求。
- 现有 ChiCTR 代码与测试仍保留在仓库中，待后续恢复稳定策略后再重新接入主流程。
- NMPA 批准公告抓取使用 Selenium 和 `undetected-chromedriver` 应对目标站点的反爬机制。
- NMPA 相关抓取默认以可见浏览器模式运行，以降低无头模式被目标站点拦截的概率；如需尝试无头模式，可设置 `CLINICAL_MONITOR_NMPA_HEADLESS=true`。
- 首次启用 Playwright 时，除了安装 Python 包，还应执行 `python -m playwright install chromium` 下载浏览器运行时；这份 Chromium 在满足条件时也会被 NMPA 复用。
- NMPA 批准公告抓取依赖可用的 Chromium 内核浏览器；程序会优先按下面顺序寻找浏览器：显式配置的 `CLINICAL_MONITOR_NMPA_BROWSER_EXECUTABLE`、项目目录内的浏览器副本、Playwright 已安装的 Chromium，最后才回退到本机已安装的 Chrome 或 Edge。
- 如果本机浏览器主版本与自动下载的驱动不匹配，程序会尝试优先读取本地浏览器可执行文件的版本信息；在 Windows 上，这一步会优先读取 exe 自身的版本元数据，避免 `chrome.exe --version` 只唤起现有浏览器会话而拿不到版本号。
- 当 `CLINICAL_MONITOR_NMPA_MAX_WORKERS=1` 时，NMPA 相关源会复用同一个 shared driver 会话；这样可以减少额外浏览器实例数量，并保持当前较稳定的启动路径。
- 当前默认启用的 `undetected-chromedriver` 使用场景主要是 NMPA；ChiCTR 虽保留相关代码，但已临时隐藏，不再作为日常并发 source 参与 `run-all`。
- 某些站点存在临时网络波动、限流或反爬验证，即使依赖安装完整，单次运行也可能失败或需要重试。
- 可通过 `CLINICAL_MONITOR_CDE_PAGE_WAIT_MS`、`CLINICAL_MONITOR_CHINA_DRUG_TRIALS_PAGE_WAIT_MS` 和 `CLINICAL_MONITOR_NMPA_PAGE_WAIT_SECONDS` 调整页面预热等待时间。
- 可通过 `CLINICAL_MONITOR_NMPA_BROWSER_CHANNEL`、`CLINICAL_MONITOR_NMPA_BROWSER_EXECUTABLE` 和 `CLINICAL_MONITOR_NMPA_BROWSER_VERSION_MAIN` 覆盖浏览器通道、可执行文件路径和主版本号。
- `run-all` 当前会按 China / NMPA / 其他源三路调度；如需进一步收紧本机浏览器并发占用，可通过 `CLINICAL_MONITOR_NMPA_MAX_WORKERS` 调小 NMPA 通道上限。
- 当前默认等待值已经按“优先速度”做过一轮下调；如果后续发现某个浏览器源在你本机上偶发不稳定，优先把对应的 `*_REQUEST_DELAY` 或 `*_PAGE_WAIT_*` 环境变量适当调回更高值。

建议按下面的顺序排查浏览器相关运行问题：

1. 先确认已安装 `.[browser,dev]`。
2. 再确认已执行 `python -m playwright install chromium`。
3. 确认本机 Chrome 或 Edge 可以正常启动，且版本不是过旧。
4. 如果 NMPA 抓取失败，优先检查浏览器版本兼容、网络连接和目标站点是否触发了反爬限制。

## 失败处理行为

`run-all` 会尝试执行所有已配置数据源。即使其中一个或多个数据源临时失败，命令仍会返回结构化 JSON，并在可行时继续生成日报，同时在结果中列出失败的数据源。

如果使用 `--skip-export`，则本次运行只执行抓取与入库，不会在结尾生成日报文件。

## 开发说明

- 默认命令行入口为 `scripts/run_cli.py`。
- 本地开发时可以使用 VS Code 中的 `Run Clinical Monitor` 任务。
