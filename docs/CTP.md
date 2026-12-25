# OpenTick CTP 行情接入文档

本文档说明 OpenTick 的 CTP 行情接入方式、两种桥接方案、配置项、协议、运行步骤、测试方法、安全注意事项和当前限制。

以下命令默认在 OpenTick 仓库根目录执行。

- 分支：`feature/ctp-market-data`
- 启用方式：默认仍使用内置离线行情；设置 `OPENTICK_DATA=ctp` 后使用 CTP 行情
- 范围：**只接入 CTP 行情（MdApi）**，不接入交易下单
- 交易：OpenTick 的纸面交易引擎保持不变，订单不会发送到 CTP
- 具体启动、局域网访问和 systemd 部署步骤见 [`DEPLOY.md`](DEPLOY.md)

---

## 1. 总体架构

CTP 的 `MdApi` 是 C++ SDK，提供实时回调，没有历史 K 线接口。OpenTick 的 Rattle 服务不直接链接 CTP 动态库；它通过一个本地 TCP 桥接进程获取行情：

```text
CTP 前置
   │
   ├── 方案 A：tools/ctp-bridge（C++，直接使用 CTP SDK）
   │
   └── 方案 B：tools/ctpcmd-bridge（Python，调用已安装的 ctpprice）
           │
           ▼
    本地 TCP，一行一条协议消息
           │
           ▼
crates/ctp（Rattle CTP 适配器）
           │
           ▼
crates/server（行情聚合、纸面交易、SSE、HTTP API）
```

适配器实现了现有的 `MarketDataProvider` 接口，因此服务器其他部分不需要区分数据来自内置生成器还是 CTP。

### 两种桥接方式

| | 方案 A：C++ bridge | 方案 B：ctpcmd bridge |
|---|---|---|
| 依赖 | CTP SDK（头文件 + `thostmduserapi_se.so`） | 已安装的 openctp `ctpcmd` + Python 3 |
| 是否编译 | 需要编译 C++ | 不需要编译 |
| 数据来源 | CTP `CThostFtdcMdApi` | `ctpprice subscribe` 的 JSON 输出 |
| 凭据 | 通过 bridge 命令行/环境提供 | 由 ctpcmd 自己的配置提供 |
| 适用场景 | 希望自包含、只依赖标准 CTP SDK | 机器上已有 ctpcmd，希望零编译使用 |

两种桥接使用相同的行协议，`crates/ctp` 不需要修改。

---

## 2. 快速开始

### 2.1 方案 A：C++ bridge

#### 构建

```sh
cd /path/to/opentick

make -C tools/ctp-bridge CTP_HOME=/opt/ctp
```

`CTP_HOME` 需要包含：

```text
$CTP_HOME/include/ThostFtdcMdApi.h
$CTP_HOME/include/ThostFtdcUserApiStruct.h
$CTP_HOME/include/ThostFtdcUserApiDataType.h
$CTP_HOME/lib/thostmduserapi_se.so
```

如果 `CTP_HOME` 下没有 SDK（例如 `/opt/ctp` 不存在或没有写权限），Makefile 会使用 `tools/ctp-bridge/fetch_sdk.sh` 把 CTP 6.7.2 下载到：

```text
tools/ctp-bridge/.ctp-sdk/
```

这个目录已被 git 忽略。也可以通过环境变量覆盖下载地址或库路径：

```sh
# 使用自己的 SDK 镜像
CTP_SDK_URL=https://your-mirror/ctp-linux64 make -C tools/ctp-bridge CTP_HOME=/opt/ctp

# SDK 库文件名字不同
make -C tools/ctp-bridge CTP_HOME=/opt/ctp \
  CTP_MD_LIB=/path/to/thostmduserapi_se.so
```

说明：

- CTP SDK 不由 OpenTick 重新分发，优先使用期货公司或 OpenCTP 提供的 SDK
- 下载脚本 `fetch_sdk.sh` 默认从 ctp2rs 镜像获取 CTP 6.7.2
- 下载带连接超时、停滞检测、重试和临时文件清理，避免网络卡住
- 构建成功会生成 `tools/ctp-bridge/ctp-bridge`

#### 运行

```sh
tools/ctp-bridge/ctp-bridge \
  --front tcp://FRONT_HOST:PORT \
  --broker 9999 \
  --user USER \
  --password PASSWORD \
  --symbols rb2601,au2602 \
  --flow ./ctp_flow/ \
  --listen 127.0.0.1:7700
```

参数说明：

| 参数 | 说明 |
|---|---|
| `--front` | CTP 前置地址，可重复指定；一个值中也可以用逗号分隔多个前置 |
| `--broker` | BrokerID |
| `--user` | 用户号 |
| `--password` | 密码 |
| `--symbols` | 订阅的合约列表，逗号分隔 |
| `--flow` | CTP flow 文件目录，默认 `./ctp_flow/` |
| `--listen` | 本地监听地址，默认 `127.0.0.1:7700` |

注意：

- `--front` 应填 **行情前置**（`marketfront`），不是交易前置
- 桥接进程会自动处理 CTP 重连
- 桥接进程本身没有认证，建议只监听 loopback
- 不要把密码写进脚本或提交到仓库；可用环境变量或临时命令行传入

#### 启动 OpenTick

```sh
OPENTICK_DATA=ctp \
OPENTICK_CTP_SYMBOLS=rb2601,au2602 \
OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv \
bazel run //crates/server:opentick
```

### 2.2 方案 B：ctpcmd bridge

前提：机器上已安装 openctp 的 `ctpcmd`，且 `ctpprice` 可用。典型配置在：

```text
~/.local/bin/ctpprice
~/.config/ctpcmd/ctp.conf
~/.config/ctpcmd/brokers.xml
```

启动桥接：

```sh
cd /path/to/opentick

python3 tools/ctpcmd-bridge/ctpcmd_bridge.py \
  --channel SimNow-Sim \
  --symbols ag2702,rb2605
```

启动 OpenTick：

```sh
OPENTICK_DATA=ctp \
OPENTICK_CTP_SYMBOLS=ag2702,rb2605 \
OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv \
bazel run //crates/server:opentick
```

`--channel` 是**必填**的，或者通过 `CTPCMD_CHANNEL` 传入。这样不会静默使用 ctpcmd 配置中的实盘通道。

注意：

- 桥接只调用 `ctpprice`，**不会调用 `ctporder`**，因此不会下单、撤单或查询真实交易账户
- 凭据由 ctpcmd 配置读取；桥接本身不读取、不打印、不通过命令行传递密码
- 默认建议用 `SimNow-Sim` 仿真通道做测试
- 如果通道名包含 `live`，桥接会打印警告
- `--symbols` 可以写 `SHFE.rb2605` 这样的交易所前缀；但 OpenTick 的 `OPENTICK_CTP_SYMBOLS` 要使用 ctpcmd 输出的纯 `InstrumentID`，例如 `rb2605`

---

## 3. OpenTick 配置

设置 `OPENTICK_DATA=ctp` 后，以下环境变量生效：

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `OPENTICK_DATA` | `seed` | 设为 `ctp` 启用 CTP 适配器 |
| `OPENTICK_CTP_SYMBOLS` | 无，CTP 模式下必填 | 逗号分隔的 CTP 合约，使用纯 `InstrumentID` |
| `OPENTICK_CTP_HOST` | `127.0.0.1` | 桥接地址 |
| `OPENTICK_CTP_PORT` | `7700` | 桥接端口 |
| `OPENTICK_CTP_CATALOG` | `ctp_instruments.csv` | 合约元数据 CSV |
| `OPENTICK_CTP_HISTORY_DIR` | `ctp_history` | 可选历史数据目录 |
| `OPENTICK_CTP_STALE_MS` | `300000` | 快照过期时间（毫秒），超过后该合约返回 NaN，服务器跳过该 tick |

原有服务器变量仍然适用：

| 环境变量 | 说明 |
|---|---|
| `OPENTICK_HOST` | 监听地址，默认 `127.0.0.1` |
| `OPENTICK_PORT` | HTTP 端口，默认 `8080` |
| `OPENTICK_TOKEN` | 可选 API token，开放到局域网或公网时需要 |

如果 `OPENTICK_CTP_SYMBOLS` 为空，程序会打印提示，CTP 模式下不会有可交易合约。

---

## 4. 合约元数据 catalog

CTP `MdApi` 提供实时行情，但不提供合约的最小变动价位、合约乘数等静态信息。OpenTick 使用 CSV 文件补充这些信息：

```csv
symbol,tick_size,multiplier,currency,max_leverage
rb2601,1,10,CNY,10
au,0.02,1000,CNY,10
```

规则：

- 第一列 `symbol` 可以写具体合约（`rb2601`），也可以写品种前缀（`rb`）
- 查找时先精确匹配合约，再匹配品种前缀
- `tick_size` 是价格单位，不是微单位；适配器会转换成内部微单位
- `multiplier` 是合约乘数
- `currency` 默认 `CNY`
- `max_leverage` 默认 `10`
- 没有找到 catalog 行时，适配器使用：
  - `tick_size = 0.01`
  - `multiplier = 1`
  - `currency = CNY`
  - `max_leverage = 10`
  - 并打印警告

示例文件：

```text
tools/ctp-bridge/ctp_instruments.sample.csv
```

示例值需要按期货公司/交易所最新规则核对。正式使用前建议从交易所或期货公司获取准确的 tick size 和合约乘数。

---

## 5. 历史数据回填

CTP `MdApi` 只有实时快照，没有历史 K 线。可选的历史文件放在 `OPENTICK_CTP_HISTORY_DIR` 下（默认 `ctp_history/`）：

```text
ctp_history/<symbol>.minute.csv
ctp_history/<symbol>.daily.csv
```

CSV 格式：

```csv
time,open,high,low,close,volume
1700000000,10.0,11.0,9.0,10.5,100
```

说明：

- `time` 是 Unix 秒级时间戳
- 表头、空行和 `#` 注释行会被跳过
- 分钟数据用于启动时的 one-minute history
- 日线数据用于启动时的 daily history
- 文件可以是空的或不存在；没有历史数据时，图表从收到的第一个实时 tick 开始
- 没有历史数据时，服务器初始 last price 为 0，纸面交易引擎会拒绝下单，直到收到真实行情
- 历史数据不会自动从 CTP 下载，需要用户自行导出或用其他数据源生成

---

## 6. 桥接协议

桥接和适配器之间使用 TCP，一行一条消息：

```text
subscribe,<symbol>,<symbol>,...
status,connected
tick,<symbol>,<epoch_ms>,<last>,<bid>,<ask>,<volume>,<open_interest>,<trading_day>
heartbeat,<epoch_ms>
```

字段说明：

| 字段 | 说明 |
|---|---|
| `symbol` | CTP `InstrumentID`，纯合约代码 |
| `epoch_ms` | 毫秒时间戳；C++ bridge 使用收到 tick 的时间，Python bridge 也使用收到时间 |
| `last` | 最新价 |
| `bid` | 买一价，无效时为 0 |
| `ask` | 卖一价，无效时为 0 |
| `volume` | 当日累计成交量；适配器会转换成每 tick 增量 |
| `open_interest` | 持仓量 |
| `trading_day` | 交易日，信息字段；C++ bridge 原始值，Python bridge 为空时用 `-` |

适配器行为：

- `subscribe` 消息目前桥接不解析；桥接启动时用自己的 `--symbols` 订阅，调用方需保证两边一致
- 适配器后台线程读取桥接收到的 tick，更新每个合约的最新快照
- 服务器每 500ms 调用一次 `next_price` / `next_tick_volume`
- 如果连接断开、心跳超时或该合约快照超过 `OPENTICK_CTP_STALE_MS`，`next_price` 返回 `NaN`
- 服务器发现价格不是有限正数时跳过该 tick，不会把旧价格写入图表或账户
- 累计成交量在交易日切换或重连后变小，适配器会按当前累计值重新开始

---

## 7. 数据流与图表行为

```text
bridge 收到行情
   → 写入本地 TCP
   → crates/ctp 后台线程更新 snapshot
   → server ticker（每 500ms）
   → next_price / next_tick_volume
   → CandleSeries.ingest_tick
   → PaperEngine.mark / alerts / replay
   → SSE 推送
```

- 实时行情会被聚合成 1 分钟 K 线
- 图表、alerts、纸面交易共用同一份最新价格
- 断线或过期时价格返回 NaN，服务器跳过该 tick
- 没有历史数据时，重启后只能从新 tick 开始；需要保留历史请提前准备 CSV

---

## 8. 安全注意事项

1. **桥接只监听本地**：默认 `127.0.0.1:7700`。桥接协议没有认证，不要把端口暴露到公网或不可信网络。
2. **不要使用 `ctporder`**：`ctpcmd` 方案只调用 `ctpprice`；`ctporder` 是交易接口，不应接入 OpenTick。
3. **实盘通道**：`ctp.conf` 可能默认配置实盘通道。桥接要求显式传入 `--channel`，避免自动选中实盘；测试建议用 `SimNow-Sim` 或其他仿真环境。
4. **凭据**：不要把 `ctp.conf`、账号、密码、`AuthCode` 提交到仓库或贴到日志。OpenTick 服务器地址使用 `OPENTICK_TOKEN` 保护对外访问。
5. **flow 目录**：CTP API 会在 flow 目录写入本地状态文件，确保进程有读写权限。
6. **第三方二进制**：ctpcmd 是第三方预编译工具，升级或替换时注意其库路径、动态库依赖和兼容性。

---

## 9. 测试与验证

运行测试：

```sh
# ctpcmd bridge 解析测试
python3 -m unittest discover -s tools/ctpcmd-bridge -p 'test_*.py'

# Web 引擎测试
node web/engine.test.mjs

# 页面构建一致性
python3 tools/build_html.py
git diff --exit-code -- crates/server/src/assets/terminal.html docs/index.html

# C++ bridge 构建
make -C tools/ctp-bridge CTP_HOME=/opt/ctp
```

测试覆盖：

- `tests/src/lib.rt` 增加了 CTP catalog、tick 行和 CSV K 线的解析测试
- `tools/ctpcmd-bridge/test_ctpcmd_bridge.py` 覆盖 JSON→tick 转换、空值、非法数据和监听地址解析
- CI 增加 Python 测试步骤
- 当前开发环境没有安装 Rattle/Bazel 工具链，因此未执行 `bazel test //tests:conformance_test`；已写好 Rattle 测试用例，需在安装 Rattle 的环境运行

已验证的内容：

- C++ bridge 使用 CTP 6.7.2 和 6.7.16 头文件编译通过
- C++ bridge 成功链接并运行 `thostmduserapi_se.so`
- 模拟桥接协议可以持续输出 tick 和 heartbeat
- 真实 `ctpprice` 做过只读 `query` / `subscribe` 验证
- ctpcmd bridge 用模拟 `ctpprice` 完整跑通 JSON 转换和客户端接收
- Web 引擎 16 项测试通过

---

## 10. 故障排查

### `make` 提示找不到 `ThostFtdcMdApi.h`

检查：

```sh
ls /opt/ctp/include
ls tools/ctp-bridge/.ctp-sdk/include
```

如果都不存在，运行：

```sh
tools/ctp-bridge/fetch_sdk.sh
make -C tools/ctp-bridge CTP_HOME=/opt/ctp
```

也可以设置 `CTP_HOME` 到实际的 SDK 目录。

### `make` 提示 `CTP library not found`

确认 SDK 中有：

```text
$CTP_HOME/lib/thostmduserapi_se.so
```

如果库名不同：

```sh
make -C tools/ctp-bridge CTP_HOME=/path/to/sdk \
  CTP_MD_LIB=/path/to/thostmduserapi_se.so
```

### SDK 下载卡住

`fetch_sdk.sh` 已配置连接超时、停滞检测和重试。仍失败时可以用浏览器或 `curl` 手动下载头文件和 `.so`，按 SDK 目录结构放入 `$CTP_HOME`，或者通过 `CTP_SDK_URL` 指向内网镜像。

### `ctpcmd_bridge.py` 提示 `--channel is required`

必填原因是为了避免自动使用实盘通道。传入：

```sh
--channel SimNow-Sim
```

或：

```sh
CTPCMD_CHANNEL='SimNow-Sim' python3 tools/ctpcmd-bridge/ctpcmd_bridge.py ...
```

### `ctpprice is not executable`

确认：

```sh
command -v ctpprice
ls -l ~/.local/bin/ctpprice
```

或者显式指定：

```sh
--ctpprice /path/to/ctpprice
```

### 启动后没有行情

可能原因：

1. 当前不是交易时段，或合约不活跃
2. `OPENTICK_CTP_SYMBOLS` 和桥接 `--symbols` 不一致
3. 合约代码已经过期或不存在
4. 行情前置地址、BrokerID、账号、密码配置错误
5. 快照超过 `OPENTICK_CTP_STALE_MS` 被判定为过期
6. ctpcmd 的 `CTPCMD_TIMEOUT` 导致订阅提前退出（ctpcmd bridge 会从子进程环境移除它）

可以用只读查询确认真实存在的合约：

```sh
ctpprice --no-pretty query ag2702
```

如果 `ctpprice query` 一直没有输出，可以临时用 ctpcmd 自带的只读 `ctporder query_price`
确认合约是否存在，但不要把 `ctporder` 接入 OpenTick，也不要通过它下单。

```sh
ctporder --no-pretty query_price --instrument ag2702
```

### 出现 `dmidecode: 未找到命令`

这是 ctpcmd/CTP 采集终端信息时的警告，不影响 JSON 行情输出。

### 端口被占用

修改桥接监听端口，并同步修改 OpenTick：

```sh
python3 tools/ctpcmd-bridge/ctpcmd_bridge.py --listen 127.0.0.1:17700 ...
OPENTICK_CTP_PORT=17700 ...
```

---

## 11. 当前限制

- 只支持 CTP 行情，不支持 CTP 交易下单
- CTP `MdApi` 不提供历史 K 线，历史需要通过 CSV 回填
- 合约元数据 catalog 需要手工维护，未自动从交易所同步
- 桥接协议没有认证，必须限制在本地网络
- 交易所节假日、夜盘日期、合约切换等业务日历没有内置处理
- 没有自动把实时 tick 持久化为历史 CSV 的功能
- ctpcmd 方案依赖第三方预编译二进制和其配置
- C++ 方案的 SDK 下载脚本默认使用 ctp2rs 镜像，生产环境建议替换为自家或期货公司提供的 SDK

---

## 12. 相关文件

| 路径 | 说明 |
|---|---|
| `crates/ctp/src/lib.rt` | Rattle CTP 适配器、解析、重连、过期过滤 |
| `crates/server/src/main.rt` | `OPENTICK_DATA` 切换、`MarketData` 分发 |
| `tools/ctp-bridge/ctp_md_bridge.cpp` | C++ CTP MdApi 桥接 |
| `tools/ctp-bridge/Makefile` | C++ bridge 构建，支持 SDK 自动下载 |
| `tools/ctp-bridge/fetch_sdk.sh` | CTP SDK 下载脚本 |
| `tools/ctp-bridge/ctp_instruments.sample.csv` | catalog 示例 |
| `tools/ctp-bridge/mock_bridge.py` | 合成行情模拟桥接 |
| `tools/ctp-bridge/README.md` | C++ bridge 英文说明 |
| `tools/ctpcmd-bridge/ctpcmd_bridge.py` | ctpcmd/ctpprice 桥接 |
| `tools/ctpcmd-bridge/test_ctpcmd_bridge.py` | ctpcmd bridge 测试 |
| `tools/ctpcmd-bridge/README.md` | ctpcmd bridge 英文说明 |
| `tests/src/lib.rt` | Rattle 解析测试 |

---

## 13. 常用命令速查

```sh
# 进入仓库
cd /path/to/opentick

# 构建 C++ bridge（自动回退到项目内 SDK）
make -C tools/ctp-bridge CTP_HOME=/opt/ctp

# 手动下载 SDK
tools/ctp-bridge/fetch_sdk.sh tools/ctp-bridge/.ctp-sdk

# 启动 C++ bridge
tools/ctp-bridge/ctp-bridge \
  --front tcp://FRONT_HOST:PORT \
  --broker 9999 --user USER --password PASSWORD \
  --symbols rb2601,au2602 \
  --flow ./ctp_flow/

# 启动 ctpcmd bridge
python3 tools/ctpcmd-bridge/ctpcmd_bridge.py \
  --channel SimNow-Sim \
  --symbols ag2702,rb2605

# 启动 OpenTick（CTP 模式）
OPENTICK_DATA=ctp \
OPENTICK_CTP_SYMBOLS=rb2601,au2602 \
OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv \
bazel run //crates/server:opentick

# 用模拟桥接调试，不需要 CTP 账号
python3 tools/ctp-bridge/mock_bridge.py --symbols rb2601,au2602

# 测试
python3 -m unittest discover -s tools/ctpcmd-bridge -p 'test_*.py'
node web/engine.test.mjs
```
