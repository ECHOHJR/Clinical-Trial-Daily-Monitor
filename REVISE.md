# REVISE

用于记录每天对项目做了什么修改、为什么修改、带来了什么收益，以及哪些点仍待观察。

## 2026-06-03

### 2026-07-03 修改概览

- 调整 NMPA 抓取相关逻辑，重点处理浏览器清理、启动失败提示、驱动版本兼容和 run-all 生命周期一致性。
- 收敛 CLI 输出，减少终端里的技术噪声。
- 更新 README 和 .env 示例，使默认行为与当前实现一致。
- 为 NMPA 和 run-all 相关行为补充测试。
- 同日回退了“headless 被拦截后自动切回 visible 重试一次”的逻辑，避免在默认有头策略下保留多余分支。
- 将 NMPA 浏览器路径解析扩展为可复用 Playwright 已安装的 Chromium，同时保留项目内浏览器和系统浏览器兜底。
- 实测确认：在当前浏览器选择顺序下，NMPA 运行后未再出现残留浏览器窗口。
- 修复了 Windows 下通过 Playwright 运行时动态取 Chromium 路径时，偶发触发的 GBK 解码线程报错；改为静态解析 Playwright 浏览器安装信息。
- 继续收紧 NMPA 相关子进程调用的解码方式后，Windows 下的 `UnicodeDecodeError` 也未再复现。

### 2026-07-03 具体修改

#### 0. ChiCTR 临时隐藏与结论记录

涉及文件：

- src/clinical_monitor/sources/base.py
- src/clinical_monitor/exporters/daily_report.py
- REVISE.md

修改内容：

- 临时将 ChiCTR 从当前启用 source registry 中移除，不再参与 `run-all` 和 `run-source`。
- 临时将 ChiCTR 从每日汇总与日报导出的可见 source 列表中移除，避免历史库中的 ChiCTR 记录继续出现在 `Source summary` 与导出统计里。
- 补记本轮针对 ChiCTR 的排查结论，包括 failure artifact 里的页面标题、HTML 片段与 WAF 特征。

修改原因：

- 当前用户机器与当前站点风控状态下，ChiCTR 的自动抓取稳定性不足，失败在运行层面会表现为两类可来回切换的现象：
  - 首页返回阿里云 WAF 滑动验证页；
  - 首页直接返回 405。
- 为避免它持续污染日常 `run-all`、`Source summary` 和日报统计，先将其从当前启用与可见路径中隐藏，保留代码与测试，待后续单独恢复。

关键结论：

- ChiCTR 站点目前不能稳定复用 China Drug Trials 那套 Playwright 浏览器上下文策略；实测会在正常页、滑动验证页、WAF 中间页和 405 之间漂移。
- Selenium + undetected-chromedriver 方案虽然偶尔可成功，但在当前环境下仍会不稳定命中：
  - `ChiCTR page did not contain expected marker: https://www.chictr.org.cn/searchproj.html`
  - `ChiCTR page request failed with status 405: https://www.chictr.org.cn/searchproj.html`
- 最新 failure artifact 已证实：首页异常页 HTML 中出现 `aliyun_waf_aa` / `aliyun_waf_bb`，并伴随“滑动验证页面”标题，说明站点风控已介入，而不是单纯解析失败。

当前处理：

- 先隐藏 ChiCTR，避免影响主流程；后续若继续恢复，应优先围绕浏览器会话预热、验证页识别、以及是否需要半自动人工介入再做独立实验。

#### 1. NMPA 浏览器清理与启动稳定性

涉及文件：

- src/clinical_monitor/sources/nmpa_approval.py

修改内容：

- driver 启动失败时，补充更容易理解的中文错误提示。
- driver 创建失败后，立即清理浏览器残留进程和临时 profile。
- driver 成功结束后，按“关闭窗口 -> quit -> stop service -> 按 pid 清理 -> 按 profile 复查 -> 删除临时 profile”的顺序加强清理。
- 增加浏览器主版本缓存，减少 Chrome/ChromeDriver 主版本不匹配时的重复探测。
- 保留默认有头运行策略。
- 回退了“无头模式被拦截后自动切回有头模式重试一次”的逻辑。
- 在未显式配置浏览器路径时，优先顺序调整为：项目目录内浏览器副本、Playwright 已安装 Chromium、系统 Chrome/Edge。
- 将 Playwright Chromium 的复用方式从运行时启动 Playwright 改为静态读取浏览器安装信息与缓存目录，避免编码噪声影响终端输出。
- 将 NMPA 内部与浏览器清理、版本探测相关的子进程调用改为字节读取后再解析，避免 Python 3.9 + GBK 环境下的子线程解码异常。

修改原因：

- NMPA 站点更容易出现浏览器残留、驱动版本不匹配和启动失败提示不清晰的问题。
- 当前策略已经回到默认有头模式，继续保留 headless 自动 fallback 的价值下降，反而增加控制流复杂度。

优势：

- 减少运行结束后的浏览器残留。
- 启动失败时更容易判断是网络、驱动版本还是本机浏览器问题。
- 降低 148/149 这类浏览器主版本失配带来的重复尝试成本。
- 在默认有头策略下，控制路径更直接。
- 已安装 Playwright Chromium 的环境不必再额外复制一份浏览器，也能让 NMPA 尽量避开用户日常 Chrome。
- 在当前用户机器上，已验证 NMPA 路径调整后浏览器残留问题不再复现。
- 在当前用户机器上，已验证之前出现的 `Exception in thread Thread-2 / UnicodeDecodeError` 不再复现。

待观察：

- 最后一个浏览器窗口/任务栏分组现象是否还能进一步收敛。
- 后续仍可继续观察不同机器、不同 Python/系统编码环境下是否还会出现新的边缘兼容问题，但当前已知残留窗口和解码噪声问题均已收敛。

#### 2. run-all 中 NMPA 生命周期调整

涉及文件：

- src/clinical_monitor/pipelines/run_all.py

修改内容：

- 当前 run-all 保留 NMPA 独立调度通道，并在 `nmpa_max_workers <= 1` 时复用同一个 shared driver 会话。
- China、NMPA、其他源当前拆分为三路调度，减少最重浏览器源与其他源之间的资源争抢。

修改原因：

- 目标是在保留 NMPA 当前稳定性的前提下，把 China 和 NMPA 从普通源中拆开，减少浏览器启动和页面预热阶段的资源争抢。

优势：

- NMPA 相关源仍然维持独立通道，不会和普通 HTTP 源混在同一组调度里。
- China 单独拆组后，实测 run-all 总耗时和 China/CDE 单源耗时均有明显下降。
- 在当前 `nmpa_max_workers = 1` 的默认配置下，仍可避免额外拉起多套 NMPA 浏览器实例。

#### 3. CLI 输出收敛

涉及文件：

- src/clinical_monitor/cli.py
- src/clinical_monitor/sources/base.py

修改内容：

- CLI logging 改为更简洁的消息输出格式。
- 对已知的 selenium cleanup 噪声告警做窄范围静默处理，例如 WinError 10054。
- `run-all` 的 JSON 输出进一步收紧：默认省略成功源里的 `failed_count=0`、`error=null`、空 `fetch_metrics`，且没有失败时不再输出空的 `failed_sources`。

修改原因：

- 原始输出中技术噪声较多，不利于日常使用和问题判断。

优势：

- 终端输出更容易读。
- 减少把清理阶段噪声误判为真正故障的概率。
- 日常 run-all 的结果更短，保留关键耗时和失败信息，但减少重复字段噪声。

#### 4. 文档与示例配置同步

涉及文件：

- README.md
- .env.example

修改内容：

- 明确 NMPA 当前默认以可见浏览器模式运行。
- 补充通过环境变量切换 headless 的说明。
- 补充 NMPA 浏览器选择顺序说明，明确 Playwright 已安装的 Chromium 也会被复用。

修改原因：

- 文档和配置示例需要与当前代码行为一致，否则后续排查会混淆。

优势：

- 降低使用成本。
- 减少“代码行为和文档不一致”导致的误解。

#### 5. 测试补充与同步

涉及文件：

- tests/test_nmpa_approval.py
- tests/test_run_all.py

修改内容：

- 补充 NMPA 清理、版本缓存、run-all 生命周期等相关测试。
- 删除已经回退的 headless fallback 对应测试。

修改原因：

- 今天修改的逻辑集中在容易回归的浏览器生命周期和运行协调路径上，需要测试兜底。

优势：

- 后续继续调整时更容易发现回归。
- 可以更放心地收缩或重构 NMPA 相关逻辑。

### 今日结论

- 必留方向：浏览器清理、驱动版本兼容、run-all 生命周期一致性、可读日志、配套测试。
- 可继续讨论方向：是否还需要进一步收缩 NMPA 启动参数，尤其是与窗口隔离相关的附加参数。

### 2026-06-03 补充：性能优化与对照排查

说明：以下内容主要来自今日未提交工作树中的优化实验与对照测试，用于保留排查结论；不代表当前这个已提交版本已经全部包含这些改动。

#### 6. China Drug Trials 性能优化（实验已验证有效）

涉及文件：

- src/clinical_monitor/sources/china_drug_trials.py
- src/clinical_monitor/config/settings.py
- src/clinical_monitor/pipelines/run_all.py
- tests/test_china_drug_trials.py

修改内容：

- 为 run-all 和 China Drug Trials 增加更细的阶段耗时统计，便于区分打开页面、列表请求、详情请求、映射解析、节流等待等成本。
- 将 China 详情页抓取从逐条请求改为批量并发抓取，并逐步放大批量，减少 page.evaluate 往返次数。
- 在详情 HTML 中优先抽取“首次公示信息日期”，对明显落在窗口外的旧记录直接跳过，避免做完整 HTML 解析。
- 评估过进一步下调 China 默认 request delay，但出于稳定性考虑未作为最终保留建议。

修改原因：

- 实测发现 China 是全链路中最主要的耗时来源，且主要成本集中在详情请求和无效旧记录解析上。

优势：

- China 单源耗时从早期 50 秒以上显著降到约 30 多秒区间。
- `detail_batches` 明显下降，`detail_request_seconds` 和 `map_record_seconds` 也都出现实测下降。
- 优化主要集中在减少无效工作和减少请求往返，不改变最终输出语义。

待观察：

- China 仍然是当前最慢的源，后续若继续优化，应优先关注详情请求链路，而不是再做高风险的节流压缩。

#### 7. run-all 调度实验

涉及文件：

- src/clinical_monitor/pipelines/run_all.py
- tests/test_run_all.py

修改内容：

- 试验过将 run-all 从“两组并行（NMPA / 非 NMPA）”改成“三组并行（China / NMPA / 其他源）”。
- 经过对照后，当前保留为“三组并行（China / NMPA / 其他源）”。

修改原因：

- 目的是验证 China 作为最重浏览器源时，单独拆组能否减少资源争抢、缩短整次墙钟时间。

优势：

- 这是一个低风险调度实验，不改抓取语义，回退成本低。
- 在当前用户机器上的对照结果中，run-all 总耗时从约 45.6 秒降到约 36.9 秒，China 单源从约 45.0 秒降到约 36.5 秒。
- CDE 也同步从约 8.9 秒降到约 5.8 秒，说明 China 被单独隔离后，不只是总墙钟时间下降，其他非 China 浏览器/HTTP 源的争抢也有所缓解。
- 实测看，China 改善最明显的不是详情请求批次数，而是浏览器启动与页面预热阶段；`open_page_seconds` 和 `page_ready_wait_seconds` 都明显下降，说明三路拆分减少了资源争抢。

待观察：

- 当前已保留为三组并行，后续仍需继续观察不同机器上 China 和 CDE 的收益是否稳定，以及是否会引入新的调度抖动。

#### 8. NMPA 启动问题排查结论

涉及文件：

- src/clinical_monitor/sources/nmpa_approval.py
- tests/test_nmpa_approval.py

修改内容：

- 为 NMPA 启动阶段增加更明确的重试日志，并将 `WinError 10054` / `urlopen error` 这一类网络型启动错误纳入真正的可重试分支。
- 明确试验过 `use_subprocess=False` 与 `patcher_force_close=False` 这两个 uc 启动参数，并结合并发模式调整做过对照，用于判断是不是今日优化导致启动失败。
- 针对 Windows 上 `chrome.exe --version` 可能只会唤起现有浏览器会话、无法稳定返回版本号的问题，改为优先读取浏览器可执行文件自身的版本元数据，再回退到命令行探测。
- `undetected-chromedriver` 失败后的普通 Selenium Chrome fallback 曾做过实验，但当前保留方案中已删除，避免引入第二套启动路径和额外失败模式。

修改原因：

- 今天多次出现 NMPA 启动阶段失败，错误集中为 `urlopen error [WinError 10054]`，随后普通 Selenium fallback 又因为拿不到本地/在线 Chrome driver 而失败。

优势：

- 日志现在可以清楚区分：是浏览器版本切换重试、启动后不可达重试，还是网络型启动错误重试。
- 已确认程序行为层面的重试真实生效，不再是“日志说在重试，实际上立即失败”。
- 在当前用户机器上，NMPA 第一次启动前就能拿到正确的 Chrome 主版本，避免先因版本不匹配拉起一次空白 Chrome 再重试。
- 实测现象上，之前会先出现空白 Chrome 页面；修正版本预检测后，已变为第一次启动就直接进入 NMPA 搜索页。

关键结论：

- 通过切回更早的已提交版本做对照，已确认旧版本同样会在 NMPA 启动阶段报 `WinError 10054`。
- 因此，当前 NMPA 启动失败不能归因于今天这轮性能优化代码；更像是当前机器/网络环境下的启动链路问题。
- 共享启动、China 单独分组、以及今天回退/试验过的 uc 启动参数（包括 `use_subprocess=False`、`patcher_force_close=False`）都不是根因，只会影响现象如何暴露。
- 当前机器上“空白 Chrome 先弹一次、随后才进入搜索页”的主要原因，并不是 NMPA 站点本身，而是第一次启动前没有稳定拿到本机 Chrome 主版本；改为读取 Windows 可执行文件版本元数据后，这个现象已消失。

待观察：

- 当前更值得继续观察的是：NMPA 启动在不同机器上是否仍能保持第一次直接成功；普通 Selenium fallback 暂不作为保留路径继续投入。

---

后续可按下面格式继续追加：

## 2026-07-03

### 修改概览

- 将 ChiCTR 从 Playwright 抓取切换为 Selenium + undetected-chromedriver 抓取，以绕开当前站点对 Playwright 分页/详情访问的 405 拦截。
- 为 ChiCTR 补充 undetected-chromedriver 冲突清理、驱动创建重试，以及浏览器主版本不匹配时的自动回退重试逻辑。
- 补充 ChiCTR 对应测试，并验证通过。

### 具体修改

#### 1. ChiCTR 浏览器抓取路径调整

涉及文件：

- src/clinical_monitor/sources/chictr.py
- tests/test_chictr.py

修改内容：

- 将 ChiCTR 的取页层从 Playwright 改为 Selenium + undetected-chromedriver。
- 保留当前的列表页和详情页解析逻辑，只替换浏览器启动和页面访问方式。

修改原因：

- 当前用户机器和站点状态下，ChiCTR 首页可访问，但 Playwright 访问分页页或详情页时会稳定触发 405/WAF 拦截。

优势：

- 让 ChiCTR 走更接近真实用户浏览器的抓取路径。
- 最大程度复用项目中 NMPA 已有的 Selenium/UC 依赖和处理经验。

待观察：

- ChiCTR 后续是否仍会对 Selenium/UC 路径触发新的反爬限制。

#### 2. ChiCTR 驱动冲突与版本兼容处理

涉及文件：

- src/clinical_monitor/sources/chictr.py
- tests/test_chictr.py

修改内容：

- 启动前主动清理 `undetected_chromedriver.exe` 已知冲突文件。
- 遇到 `WinError 183` / `FileExistsError` 这类驱动落地冲突时，清理后自动重试。
- 迁移 NMPA 中已经验证过的浏览器主版本探测与 `SessionNotCreatedException` 版本回退逻辑：当错误信息显示 `ChromeDriver 150` 但本机浏览器是 `148` 时，ChiCTR 会自动切换到 148 再重试。

修改原因：

- 当前用户机器上，ChiCTR Selenium 路径先后暴露出驱动文件冲突和 ChromeDriver/本机浏览器主版本不匹配问题。
- 这些问题都属于浏览器启动链路问题，适合直接复用 NMPA 已验证有效的处理方式。

优势：

- 减少因 `undetected_chromedriver` 缓存目录残留造成的一次性启动失败。
- 降低 Chrome 148 / 149 / 150 这类主版本漂移导致的会话创建失败概率。
- 让 ChiCTR 和 NMPA 在浏览器版本兼容问题上的处理方式保持一致。

待观察：

- 在 `run-all` 并发场景下，ChiCTR 是否还会与 NMPA 争抢同一套 UC 驱动缓存文件。

#### 3. ChiCTR 测试同步

涉及文件：

- tests/test_chictr.py

修改内容：

- 为 ChiCTR 增加文件冲突重试测试。
- 为 ChiCTR 增加浏览器主版本提取与回退测试。
- 为 ChiCTR 增加 `SessionNotCreatedException` 后按浏览器主版本回退再启动的测试。

修改原因：

- 这轮 ChiCTR 改动集中在浏览器启动和驱动兼容链路，属于高回归区域，需要测试兜底。

优势：

- 后续继续调整 ChiCTR 驱动策略时，更容易识别回归。

待观察：

- 如果后续继续把 NMPA 更多驱动清理逻辑复用到 ChiCTR，应同步扩充对应测试。

## YYYY-MM-DD

### 模板：修改概览

-

### 模板：具体修改

#### 1. 标题

涉及文件：

-

修改内容：

-

修改原因：

-

优势：

-

待观察：

-
