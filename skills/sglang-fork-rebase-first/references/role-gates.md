# 按角色的两道门：静态契约 + CPU 冒烟

来源：GLM-5.4 移植（2026-11-21 ~ 11-26，分支 ds-dev-glm-5-loop-*，EPD E/P/D，B200）。这一轮静态契约
核对过了，运行期仍连环出事：vit-server 拉任务协议没迁（E 缺 `/epd/transfer`、`/health_forward`、`/ready`，
11-22 的契约报告里已经报 MISSING，口头放过了）；P 的 mm receiver 指标重复注册崩溃（PR 26/N）；E 开
`--vit-server-url --enable-metrics` 时 `VitFetchCollector` 重复注册崩溃（PR 29/N）；`/epd/transfer` 读不存在的
`metrics_collector` 属性 500（PR 30/N）；D 不展开图片占位符（PR 31/N）；P 缺 `SGLANG_EMBEDDING_IB_DEVICE`、
D 缺 `--require-encoder-task-results`；最后 Encoder 侧监控由别人补了一版（PR 33/N）。

共同根因：门禁只问「定义和写入点在不在仓库里」，从没按**角色**问「这个角色、这组启动参数、这个镜像，
起来以后注册了哪些族、开了哪些路由」。下面两道门补的就是这个，基线是线上同角色的 DS pod，不是契约文件。

## 第一道门：按角色的静态核对（秒级）

1. **契约缺项必须落 waiver**。SKILL.md 步骤 7 的核对命令加 `--waivers "$ARTIFACTS/waivers.tsv"`，TSV 正好四列
   `kind<TAB>key<TAB>理由<TAB>批准人`，列数不对或同一项写两次直接拒收。没进文件的缺项退出码一律非零，口头「先不管」不算。
   这一轮 `sglang:as_*`（AS 不交付）可以进 waiver；`/epd/transfer` 不能，它是 EPD 交付的入口。
2. **启动参数按角色对齐基线**。`check_launch_args.py --repo <交付 worktree> --yaml <每个角色>` 零退出码；
   再把每个角色的启动行、`SGLANG_*` / `MODEL_ID` / `MC_*` / `MOONCAKE*` / `NCCL_IB*` 环境变量和线上 DS 同角色
   pod 逐项 diff，差异逐条写理由。发版 YAML 相对上一版只允许改镜像和权重；YAML 里 `sed` 改 site-packages
   的热补丁直接判失败，改回代码。
3. **`getattr(self, "metrics_collector", None)` 这类读取要有赋值**。重放引入的组件读属性时，用 ast-grep
   找出读取点，逐个确认所在类的 `__init__` 赋过值（PR 30/N 就是读了从没赋过的属性）。

## 第二道门：CPU 冒烟（每角色约 20 s，不占 GPU）

`scripts/cpu_smoke.py` 在**交付镜像**里用真实启动行解析 `ServerArgs`，按线上进程分组（scheduler / tokenizer /
detokenizer / encoder）调真实的 collector 构造函数，导出注册的指标族与 encoder 路由表，和同角色基线求差。
进程内不清空 registry，同一进程两处注册同名指标会以 `DuplicateTimeseries` 报出来。

### 取基线（线上同角色 DS pod，只读）

```bash
# virtualMachine 上，KUBECONFIG 指向团队配置；pipefail 让抓取失败时整条命令非零
set -o pipefail
kubectl exec $POD -c model-server-0 -- curl -fsS localhost:8000/metrics \
  | awk '/^# TYPE/{print $3}' | sort -u > ds_decode.txt
# 启动行要 shell 转义后落盘，JSON 参数不带引号会让 argparse 报 unrecognized arguments: true, ...
kubectl exec $POD -c model-server-0 -- sh -c 'tr "\0" "\n" < /proc/1/cmdline' \
  | python3 -c 'import shlex,sys; print(shlex.join(sys.stdin.read().split("\n")[:-1]))' > cmd_decode.txt
```

有的 pod 主进程是 `sleep inf`，服务由 exec 拉起，这时按 `ps -eo pid,args | grep launch_server` 找真实 pid。
线上没有 DS 的 E 实例时，E 的基线取上一版 GLM/DS 交付镜像的冒烟结果（族名 + 路由）。

### 跑

```bash
docker run --rm --security-opt seccomp=unconfined \
  -e NVIDIA_VISIBLE_DEVICES=void -e CUDA_VISIBLE_DEVICES= -e MODEL_ID=$MODEL_ID \
  -v $PWD:/w -v $M:$M:ro --entrypoint /opt/sglang/bin/python3 $DELIVERY_IMAGE \
  /w/cpu_smoke.py --role D --cmd /w/cmd_decode.txt --model-path $M \
  --ib-device mlx5_bond_0 --baseline /w/ds_decode.txt
# E 加 --baseline-routes /w/e_routes.txt；H20 等 Hopper 卡加 --capability 9.0
```

退出码 0 = 启动行开了 `--enable-metrics`、所有构造步骤成功、且「基线有、冒烟没注册」为空；空的基线文件直接拒收。
输出 `FAIL <进程>/<步骤>` 是构造崩溃，`GAP <族或路由>` 是缺口，`SMOKE_JSON` 一行是完整结果（各进程的族、
scheduler label、路由、traceback）。E 没给 `--baseline-routes` 时会提示「路由未核对」。draft 权重和目标权重不是
同一份时用 `--draft-model-path` 指过去。

### 没有 GPU 时要绕的四处

| 现象 | 原因 | 处理 |
|---|---|---|
| `import numpy` 抛 `KeyboardInterrupt`，或 opentelemetry 报 `can't start new thread` | docker 默认 seccomp 挡线程创建；`OPENBLAS_NUM_THREADS=1` 只能盖住 numpy | `--security-opt seccomp=unconfined` |
| `No accelerator (CUDA, ...) or platform plugin is available`（`arg_groups/serving_hook.py` get_device）；改 `--device cpu` 又被 megamoe「needs a CUDA SM90 GPU」拒 | 参数解析就要硬件信息 | 脚本强制 `--device cuda`，并 `override_platform(...)` + 改写 `torch.cuda.get_device_capability/device_count` |
| `Invalid IB devices specified for all GPUs: ['mlx5_6']` | 线上 IB 设备名本机没有 | `--ib-device` 换成本机 `ibv_devices` 里有的 |
| `unrecognized arguments: true, num_threads: 8}` | 抓启动行时 JSON 参数没加引号 | 抓取时 `shlex.join` |

权重目录只读 config，本机要有同一份权重（或至少 config/tokenizer）。

### 实测

| 镜像 | D | P | E | 结论 |
|---|---|---|---|---|
| `shenguoyang01_20261123_220256`（修复后） | 186 族，0 失败，0 缺口 | 186，0，0 | 61，0，0 | 覆盖线上 GLM 各 pod 并集（D 142 / P 145 / E 51），DS 线上有而冒烟没有 = 空 |
| `liyanzhen01_20261121_182102`（11-21 首版） | `scheduler/mm_receiver` DuplicateTimeseries `mm_receiver_waiting_requests`；缺 `num_epd_local_mm_requests` | 同 D | `workflow_vit_fetch` DuplicateTimeseries `vit_fetch_tasks_count`；路由缺 `/epd/transfer` `/flush_cache` `/health/simple` `/health/transfer` `/list_vit_caches` | 一分钟内复现 PR 26/N、29/N 和 vit-server 没迁 |

老镜像连启动行都解析不过：E 不认 `--vit-server-url`，D 不认 `--require-encoder-task-results`，
`--dsa-*-backend q8kv8_sm100` 非法，P 的 `--enable-prefill-cp` 被 `glm_loop_hook.py` 拒。参数被拒本身就是
第一道门 2 的失败，冒烟时临时去掉这些参数只是为了继续往下看。

## 两道门都拦不住的（仍要 GPU）

- **惰性族**：带 label 的 Counter/Histogram 在第一次 `.labels()` 之前不出现在 `/metrics`。这一轮 D 侧
  「缺」的 `cached_tokens`、`inter_token_latency_seconds`、`num_so_requests`、`max_total_num_tokens_swa`、
  `decode_deferred_kv_release*`、`request_time_per_output_token_seconds` 冒烟里都注册了，线上空只是流量没
  打到（无缓存命中、无结构化输出、无 SWA、每请求只出 1 个 token）。判法：冒烟有 + 线上无 = 流量问题；
  冒烟无 = 代码缺口。要确认就在 GPU 上按与 DS 相同的流量组合（文本 / 图 / 视频、流式、长输出）打一轮再比族名，
  并看样本非零。
- **面板查的名字不对**：族都在，面板还是 No data。这一轮 DeepSeek 文件夹的面板查
  `time_per_output_token_seconds`、`request_waitting_time`、`request_zmq_time_*`、`cache_hit/cache_all`，
  DS v41 和 GLM 都不导出这些名字（实际是 `inter_token_latency_seconds`、`request_waiting_time`、
  `request_zmq_time_seconds_*`、`cache_hit_rate`）。查法见 references/monitoring-contract.md 第七节，按面板
  JSON 逐条求值，不要从指标名猜。`dp_rank="0"` 过滤的面板在非 DP 部署下就是没有数，不改。
- **链路行为**：mooncake 传输、E 在 vit-server 注册（`result count mismatch: expected 1, got 0`）、P 等 embedding
  无超时、D 占位符展开（PR 31/N）、精度。
