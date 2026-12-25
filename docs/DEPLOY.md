# OpenTick CTP 启动与部署文档

本文档总结在本机使用已有 `ctpcmd`（`ctpprice`）作为行情源，启动 OpenTick 并开放局域网 UI 的完整流程。

- 数据范围：只接入 CTP 行情，不调用 `ctporder`，不会向 CTP 下单
- 交易：仍使用 OpenTick 的纸面交易引擎
- 当前分支：`feature/ctp-market-data`
- 当前使用的行情通道：`GTJA-Live`（只读行情）；测试建议改用 `SimNow-Sim`
- 当前运行目录：`/home/ding/Documents/deepseek-harness/default-workspace/opentick`

---

## 0. 快速开始

```sh
cd /home/ding/Documents/deepseek-harness/default-workspace/opentick

# 终端 1：启动行情桥接
python3 tools/ctpcmd-bridge/ctpcmd_bridge.py \
  --channel GTJA-Live --symbols ag2702 --listen 127.0.0.1:7700

# 终端 2：启动 OpenTick
export OPENTICK_HOST=0.0.0.0
export OPENTICK_PORT=8080
export OPENTICK_TOKEN="$(openssl rand -hex 16)"
printf '%s' "$OPENTICK_TOKEN" > /tmp/opentick_token
export OPENTICK_DATA=ctp
export OPENTICK_CTP_SYMBOLS=ag2702
export OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv
echo "打开: http://192.168.3.111:8080/?token=$OPENTICK_TOKEN"
./build/opentick

# 停止
pkill -f '[c]tpcmd_bridge.py'
pkill -x opentick
```

如果 `build/opentick` 不存在，先执行第 4.1 节的构建命令。

---

## 1. 部署拓扑

```text
CTP 前置 / ctpcmd
      │
      ▼
ctpprice subscribe（由 ctpcmd_bridge.py 启动）
      │ JSON 行
      ▼
tools/ctpcmd-bridge/ctpcmd_bridge.py
      │ 本地 TCP，127.0.0.1:7700
      ▼
OpenTick（build/opentick）
      │ HTTP / SSE，0.0.0.0:8080
      ▼
局域网浏览器
      http://<本机IP>:8080/?token=...
```

端口约定：

| 端口 | 绑定 | 用途 |
|---|---|---|
| `7700` | `127.0.0.1` | CTP bridge 到 OpenTick 的内部协议，不对外暴露 |
| `8080` | `0.0.0.0` | OpenTick UI 和 HTTP API，可局域网访问 |

---

## 2. 目录、文件与工具

假设当前用户为 `ding`：

| 路径 | 说明 |
|---|---|
| `/home/ding/Documents/deepseek-harness/default-workspace/opentick` | OpenTick 仓库 |
| `.../opentick/build/opentick` | 当前运行的 OpenTick 二进制 |
| `.../opentick/tools/ctpcmd-bridge/ctpcmd_bridge.py` | ctpcmd 薄桥接 |
| `.../opentick/tools/ctp-bridge/` | 另一套直接使用 CTP MdApi 的 C++ bridge |
| `/home/ding/.local/bin/ctpprice` | ctpcmd 行情命令包装器 |
| `/home/ding/.config/ctpcmd/ctp.conf` | ctpcmd 账号、通道、flow 路径 |
| `/home/ding/.config/ctpcmd/brokers.xml` | ctpcmd 前置地址和认证配置 |
| `/home/ding/Documents/deepseek-harness/default-workspace/rattle` | 本机放置的 Rattle 源码树 |
| `/home/ding/.local/bin/bazel` | Bazel 9.3.1 |

本机已准备：

- Bazel 9.3.1：`~/.local/bin/bazel`
- 预编译 Rattle 工具链：`../rattle`（社区预编译包，commit `3237c1496`，已校验 SHA256）
- OpenTick 可执行文件：`build/opentick`

---

## 3. 前置检查

```sh
cd /home/ding/Documents/deepseek-harness/default-workspace/opentick

# 行情命令可用
command -v ctpprice
ls -l /home/ding/.local/bin/ctpprice

# ctpcmd 配置可读
ls -l /home/ding/.config/ctpcmd/ctp.conf
ls -l /home/ding/.config/ctpcmd/brokers.xml

# Rattle 编译器存在
ls -l /home/ding/Documents/deepseek-harness/default-workspace/rattle/rattle/build/rattle
```

`ctp.conf` 包含密码，权限应保持 `600`，不要提交到仓库，也不要贴到日志。

---

## 4. 构建 OpenTick

### 4.1 预编译 Rattle 直接构建（当前使用）

当前环境中 `bazel run` 的完整依赖下载和证明工具链没有跑完，因此运行文件是用预编译 Rattle 编译器直接构建的：

```sh
cd /home/ding/Documents/deepseek-harness/default-workspace/opentick

R=/home/ding/Documents/deepseek-harness/default-workspace/rattle/rattle
OP=/home/ding/Documents/deepseek-harness/default-workspace/opentick

$R/build/rattle build --unproved -O3 --threads 4 \
  --crate-name opentick --output $OP/build/opentick \
  --library-crates core,os,access,heap,global,alloc,std \
  core=$R/library/core/src/lib.rt \
  os=$R/library/os/src/lib.rt,core \
  access=$R/library/access/src/lib.rt,core,os \
  heap=$R/library/heap/src/lib.rt,core,access,os \
  global=$R/library/global/src/lib.rt,core \
  alloc=$R/library/alloc/src/lib.rt,core,global \
  std=$R/library/std/src/lib.rt,core,access,alloc,global,heap,os \
  opentick_types=$OP/crates/types/src/lib.rt,core,std \
  opentick_series=$OP/crates/series/src/lib.rt,core,std,opentick_types \
  opentick_indicators=$OP/crates/indicators/src/lib.rt,core,std,opentick_types \
  opentick_geometry=$OP/crates/geometry/src/lib.rt,core,std \
  opentick_dom=$OP/crates/dom/src/lib.rt,core,std \
  opentick_engine=$OP/crates/engine/src/lib.rt,core,std,opentick_types \
  opentick_replay=$OP/crates/replay/src/lib.rt,core,std,opentick_types \
  opentick_adapters=$OP/crates/adapters/src/lib.rt,core,std,opentick_types \
  opentick_ctp=$OP/crates/ctp/src/lib.rt,core,std,opentick_types,opentick_adapters \
  opentick=$OP/crates/server/src/main.rt,core,std,opentick_types,opentick_series,opentick_indicators,opentick_geometry,opentick_dom,opentick_engine,opentick_replay,opentick_adapters,opentick_ctp
```

说明：

- `--unproved` 跳过 Rattle 证明检查，只用于本地运行和开发
- 该命令会生成 `build/opentick`
- 当前代码已适配当前 Rattle dialect 的 `Mutex::lock() -> Result`，使用了 `.lock().unwrap()`
- 需要 Rattle 编译器版本与源码匹配；当前工具链位于 `../rattle`

### 4.2 Bazel 完整证明构建（可选）

在完整安装 Rattle、Bazel 和网络可用时：

```sh
cd /home/ding/Documents/deepseek-harness/default-workspace/opentick
bazel run //crates/server:opentick
```

该方式会检查 Rattle 证明，要求：

- x86-64 Linux、AVX2
- 至少约 16 GiB 内存用于后续构建；首次 bootstrap 需要 32 GiB
- 能访问 Bazel 依赖、Rust 工具链和 AnTT 相关源码

当前机器的限制：

- 内存约 7.7 GiB + 7.7 GiB swap
- Bazel 加载阶段下载 `rules_rust`、`protobuf` 等依赖时很慢，未完成
- 因此当前运行使用 4.1 的预编译 Rattle 构建，而不是完整证明构建

### 4.3 可选：编译 C++ CTP bridge

如果不使用 ctpcmd，可以直接使用 CTP SDK：

```sh
make -C tools/ctp-bridge CTP_HOME=/opt/ctp
```

如果 `/opt/ctp` 没有 SDK，Makefile 会自动下载到 `tools/ctp-bridge/.ctp-sdk/`。该方式不需要 Python/ctpcmd，但需要 CTP SDK。两种 bridge 使用相同的行协议，OpenTick 配置一致。

---

## 5. 启动 CTP 行情桥接

### 5.1 使用 ctpcmd（当前部署方式）

在一个终端中运行：

```sh
cd /home/ding/Documents/deepseek-harness/default-workspace/opentick
python3 tools/ctpcmd-bridge/ctpcmd_bridge.py \
  --channel GTJA-Live \
  --symbols ag2702 \
  --listen 127.0.0.1:7700
```

也可以使用 tmux：

```sh
tmux new -s ctp-bridge
# 在 tmux 中运行上面的 python3 命令
```

说明：

- `--channel` 必填；也可通过 `CTPCMD_CHANNEL` 环境变量提供
- 当前 `ctp.conf` 默认使用 `GTJA-Live` 实盘通道，但这个桥接只调用 `ctpprice`，是只读行情
- 如果要使用 `SimNow-Sim`，需要同时把账号密码切换为 SimNow 账号；只改 `--channel` 不够
- `ctpprice subscribe` 不会产生心跳，`ctpcmd_bridge.py` 会每秒补一个 heartbeat
- 桥接不要监听 `0.0.0.0:7700`，它没有认证，只应监听本机
- 当前配置下 `ag2702` 已验证可收到实时 tick；非交易时段没有新 tick

### 5.2 使用 C++ bridge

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

`--front` 要填行情前置地址（`marketfront`），不是交易前置。

---

## 6. 启动 OpenTick 服务

### 6.1 生成并保存 token

```sh
cd /home/ding/Documents/deepseek-harness/default-workspace/opentick

export OPENTICK_TOKEN="$(openssl rand -hex 16)"
printf '%s' "$OPENTICK_TOKEN" > /tmp/opentick_token
chmod 600 /tmp/opentick_token
```

也可以使用固定 token，但不要使用空 token；开放到局域网时必须有认证。

### 6.2 启动命令

```sh
cd /home/ding/Documents/deepseek-harness/default-workspace/opentick

export OPENTICK_HOST=0.0.0.0
export OPENTICK_PORT=8080
export OPENTICK_TOKEN="$(cat /tmp/opentick_token)"
export OPENTICK_DATA=ctp
export OPENTICK_CTP_SYMBOLS=ag2702
export OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv

./build/opentick
```

启动成功会看到：

```text
OpenTick is running: open http://0.0.0.0:8080 in your browser
```

日志里还会看到：

```text
opentick: CTP data for 1 symbol(s) from bridge 127.0.0.1:7700
```

可以用 `tmux` 或 `nohup` 让它持续运行：

```sh
tmux new -s opentick-server
# 在 tmux 中执行启动命令
```

或：

```sh
nohup env \
  OPENTICK_HOST=0.0.0.0 \
  OPENTICK_PORT=8080 \
  OPENTICK_TOKEN="$(cat /tmp/opentick_token)" \
  OPENTICK_DATA=ctp \
  OPENTICK_CTP_SYMBOLS=ag2702 \
  OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv \
  ./build/opentick > /tmp/opentick-server.log 2>&1 &
```

---

## 7. 访问 UI

取得本机局域网 IP：

```sh
ip -4 addr show scope global | grep 'inet '
```

当前机器是 `192.168.3.111`，因此浏览器访问：

```text
http://192.168.3.111:8080/?token=你的token
```

本机访问：

```text
http://127.0.0.1:8080/?token=你的token
```

说明：

- 没有 token 时，UI 首页可能仍能加载，但 API 会返回 `401`
- 使用 token 时页面会自动从 `?token=` 读取并带上 API 请求
- 如果使用主机名访问，建议设置 token；不带 token 时默认只接受 `localhost` 或 IP 形式的 Host，主机名可能返回 403
- 如果系统防火墙开启，放行 8080，例如：
  ```sh
  sudo ufw allow 8080/tcp
  ```

---

## 8. 验证运行

```sh
TOKEN="$(cat /tmp/opentick_token)"

# 健康检查
curl -s http://127.0.0.1:8080/api/health

# 合约和最新价格
curl -s "http://127.0.0.1:8080/api/instruments?token=$TOKEN"

# K 线
curl -s "http://127.0.0.1:8080/api/candles?symbol=1&tf=1m&limit=5&token=$TOKEN"

# SSE 实时推送（按 Ctrl-C 停止）
curl -sN "http://127.0.0.1:8080/api/stream?token=$TOKEN"

# 局域网 UI 状态
curl -s -o /dev/null -w '%{http_code}\n' \
  "http://192.168.3.111:8080/?token=$TOKEN"
```

正常时：

- `/api/health` 返回 `{"ok":true,"name":"opentick","server":"native"}`
- `/api/instruments` 返回 `ag2702` 的 `last`、`bid`、`ask`
- `/api/stream` 每 500ms 左右推送一行 `data: ...`
- 不带 token 调用 `/api/instruments` 返回 `401`

交易时段内 `ag2702` 收到新 tick 后，`/api/candles` 会持续出现新的 1 分钟 K 线。非交易时段或行情过期超过 `OPENTICK_CTP_STALE_MS` 后，`last` 可能显示为 0，这是当前适配器的过期行情保护。

---

## 9. 停止与重启

### 9.1 当前方式

查看进程：

```sh
ps -ef | grep -E 'ctpcmd_bridge|build/opentick' | grep -v grep
ss -lntp | grep -E ':7700|:8080'
```

停止：

```sh
pkill -f '[c]tpcmd_bridge.py'
pkill -x opentick
```

如果使用 tmux：

```sh
tmux kill-session -t ctp-bridge
tmux kill-session -t opentick-server
```

重启时重新执行第 5、6 节的命令。若仓库已更新源码，需要重新执行第 4.1 节的构建命令。

### 9.2 使用 systemd user service（可选）

可把两个进程交给 systemd 管理。示例文件不随本仓库提供，按需创建。

`~/.config/systemd/user/opentick-ctp-bridge.service`：

```ini
[Unit]
Description=OpenTick ctpcmd market data bridge
After=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /home/ding/Documents/deepseek-harness/default-workspace/opentick/tools/ctpcmd-bridge/ctpcmd_bridge.py --channel GTJA-Live --symbols ag2702 --listen 127.0.0.1:7700
Restart=always
RestartSec=2

[Install]
WantedBy=default.target
```

`~/.config/opentick/ctp.env`（权限设为 600）：

```ini
OPENTICK_HOST=0.0.0.0
OPENTICK_PORT=8080
OPENTICK_TOKEN=替换为你的token
OPENTICK_DATA=ctp
OPENTICK_CTP_SYMBOLS=ag2702
OPENTICK_CTP_CATALOG=/home/ding/Documents/deepseek-harness/default-workspace/opentick/tools/ctp-bridge/ctp_instruments.sample.csv
```

`~/.config/systemd/user/opentick-ctp.service`：

```ini
[Unit]
Description=OpenTick CTP terminal
After=network-online.target opentick-ctp-bridge.service
Wants=opentick-ctp-bridge.service

[Service]
Type=simple
WorkingDirectory=/home/ding/Documents/deepseek-harness/default-workspace/opentick
EnvironmentFile=%h/.config/opentick/ctp.env
ExecStart=/home/ding/Documents/deepseek-harness/default-workspace/opentick/build/opentick
Restart=always
RestartSec=2

[Install]
WantedBy=default.target
```

启用：

```sh
systemctl --user daemon-reload
systemctl --user enable --now opentick-ctp-bridge.service
systemctl --user enable --now opentick-ctp.service
```

查看日志：

```sh
journalctl --user -u opentick-ctp-bridge.service -f
journalctl --user -u opentick-ctp.service -f
```

---

## 10. 合约目录和历史数据

OpenTick 需要合约最小变动价位、合约乘数等元数据：

```text
tools/ctp-bridge/ctp_instruments.sample.csv
```

格式：

```csv
symbol,tick_size,multiplier,currency,max_leverage
ag2702,1,15,CNY,10
```

当前 `ag2702` 可以匹配示例文件中的 `ag` 行。正式使用请按期货公司/交易所规则核对。

CTP 不提供历史 K 线，历史数据需放在 `OPENTICK_CTP_HISTORY_DIR`（默认 `ctp_history/`）：

```text
ctp_history/ag2702.minute.csv
ctp_history/ag2702.daily.csv
```

格式：

```csv
time,open,high,low,close,volume
1700000000,10.0,11.0,9.0,10.5,100
```

没有历史文件时，图表从第一个实时 tick 开始。完整说明见 [`CTP.md`](CTP.md)。

---

## 11. 安全注意事项

1. **只监听必要的端口**：OpenTick 监听 `0.0.0.0:8080` 时必须有 `OPENTICK_TOKEN`。
2. **CTP bridge 不暴露到局域网**：`127.0.0.1:7700` 没有认证；只在同机使用。
3. **不要调用 `ctporder`**：桥接只调用 `ctpprice`。`ctporder` 是交易接口，不能接入 OpenTick 的自动流程。
4. **实盘通道**：当前 `ctp.conf` 默认 `GTJA-Live`；只做只读行情，但建议测试时换成 SimNow 并同时更换账号密码。
5. **凭据文件**：`ctp.conf` 含密码，权限保持 600；不要提交到 git。
6. **token 文件**：`/tmp/opentick_token` 或 systemd env 文件也应限制权限，且不要提交。
7. **第三方工具**：ctpcmd 为 openctp 预编译工具；Rattle 工具链为社区预编译包；使用前确认来源和校验和。

---

## 12. 故障排查

### 页面打不开

检查：

```sh
ss -lntp | grep 8080
ip -4 addr show scope global | grep 'inet '
sudo ufw status
```

确认访问的是正确的局域网 IP，且防火墙放行 8080。

### 返回 401

请求没有带 token，或者 token 不一致。API 调用需要：

```text
?token=你的token
```

或请求头：

```text
X-OpenTick-Token: 你的token
```

### 返回 403 或 Host 被拒绝

不带 token 时，默认只接受 `localhost` 或 IP 形式的 Host。通过主机名/域名访问时设置 `OPENTICK_TOKEN`，并使用：

```text
http://主机名:8080/?token=...
```

### 行情一直不更新

检查：

1. 当前是否为交易时段；非交易时段或休市日没有新 tick
2. `OPENTICK_CTP_SYMBOLS` 和 bridge 的 `--symbols` 是否一致
3. 合约是否仍存在且活跃
4. `ctp.conf` 的账号、密码、通道是否正确
5. `ctpcmd_bridge.py` 是否仍在运行
6. 行情是否超过 `OPENTICK_CTP_STALE_MS`

只有一个合约在活跃交易时，可以先用：

```sh
ctpprice --no-pretty --timeout 8000 query ag2702
```

确认合约存在。`ctpprice query` 对不存在或过期合约可能一直等到超时。

### 启动时报 Mutex 相关编译错误

当前 Rattle dialect 的 `std::sync::Mutex::lock` 返回 `Result`，代码使用 `.lock().unwrap()`。如果使用其他 Rattle 版本出现类型不匹配，需要确认该版本 `lock` 的返回类型。本分支已在提交 `538a928` 修复。

### `bazel run` 卡在 Loading

完整 Bazel 构建需要下载 `rules_rust`、`protobuf` 等依赖，并准备 AnTT/Rust 证明工具链。当前机器网络较慢且内存有限，曾卡在 `currently loading: crates/server`。临时运行可以使用第 4.1 节的预编译 Rattle 直接构建。

### `ctpcmd_bridge.py` 提示 `--channel is required`

必须显式指定通道：

```sh
--channel GTJA-Live
```

或：

```sh
CTPCMD_CHANNEL=GTJA-Live python3 tools/ctpcmd-bridge/ctpcmd_bridge.py --symbols ag2702
```

### `ctpprice is not executable`

检查：

```sh
command -v ctpprice
ls -l /home/ding/.local/bin/ctpprice
```

或显式指定：

```sh
--ctpprice /home/ding/.local/bin/ctpprice
```

### `dmidecode: 未找到命令`

这是 CTP 采集终端信息时的警告，不影响行情 JSON 输出。

### 端口冲突

修改 bridge 和 OpenTick 的端口：

```sh
python3 tools/ctpcmd-bridge/ctpcmd_bridge.py --listen 127.0.0.1:17700 ...
OPENTICK_CTP_PORT=17700 ...
OPENTICK_PORT=18080 ...
```

同时修改访问 URL 和 `OPENTICK_TOKEN` 不变。

---

## 13. 快速命令清单

```sh
# 1. 进入仓库
cd /home/ding/Documents/deepseek-harness/default-workspace/opentick

# 2. 重新构建（预编译 Rattle，跳过证明）
R=/home/ding/Documents/deepseek-harness/default-workspace/rattle/rattle
OP=/home/ding/Documents/deepseek-harness/default-workspace/opentick
# 使用第 4.1 节完整命令

# 3. 启动行情桥接
python3 tools/ctpcmd-bridge/ctpcmd_bridge.py \
  --channel GTJA-Live --symbols ag2702 --listen 127.0.0.1:7700

# 4. 启动 OpenTick
export OPENTICK_HOST=0.0.0.0
export OPENTICK_PORT=8080
export OPENTICK_TOKEN="$(cat /tmp/opentick_token)"
export OPENTICK_DATA=ctp
export OPENTICK_CTP_SYMBOLS=ag2702
export OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv
./build/opentick

# 5. 验证
TOKEN="$(cat /tmp/opentick_token)"
curl -s "http://127.0.0.1:8080/api/instruments?token=$TOKEN"

# 6. 停止
pkill -f '[c]tpcmd_bridge.py'
pkill -x opentick
```

---

## 14. 相关文档

- [`CTP.md`](CTP.md)：CTP 行情接入、协议、配置、历史回填和排错完整说明
- [`../tools/ctpcmd-bridge/README.md`](../tools/ctpcmd-bridge/README.md)：ctpcmd bridge 说明
- [`../tools/ctp-bridge/README.md`](../tools/ctp-bridge/README.md)：C++ CTP bridge 说明
- [`../README.md`](../README.md)：项目总览和构建说明
