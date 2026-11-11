# Day0 必带清单：指标与线上契约、框架优化、组合特性经验

三张表取自 2026-11 对三条研发分支的梳理：ds `origin/master-dsv41-flash`（tip 53044dfa8f，基线 8bd60a9913）、
kimi `origin/master-kimi-k3`（c2714a190e / a23f6ea090）、glm `origin/master-glm`（abd4b778be / 34af3ff386），
对照社区 upstream/main fa703d685a。三张表的约束强度不同：

| 表 | 约束 | 在流程里的位置 |
|---|---|---|
| 表一 指标与线上契约 | 一个不能少 | 第 1 步并入 pick 集；第 7 步 emit 出的契约与本表求并集，本表有、契约没有的补进契约。只有交付不开对应部署形态（PD、EPD、HiCache、L3）时才能挪进 `contract-excluded.tsv`，理由写部署形态 |
| 表二 框架优化 | 必须带上 | 第 1 步直接进 pick 集，不再逐项问；落点被社区重写的按 L2 在社区落点重实现，开关保持默认关；「按条件带」那部分看交付模型和特性 |
| 表三 组合特性经验 | 争取，不保证 | 第 5.5 步：表一、表二重放完且门禁与契约通过后，按交付要开的特性组合起服务，找出当前卡点，对照本表攻坚；做不完的写进报告未完成项，不阻塞交付 |

源提交会随分支推进过时。每轮开工先复核：指标用 `git log -S'<族名>' OLD_BASE..FORK`，优化和组合经验用
`git log --grep=<卡号> OLD_BASE..FORK`，新出现的同类提交补进表里再开工。

## 表一 指标与线上契约（一个不能少）

所有族共用 label：`model_name`、`engine_type`、`tp_rank`、`pp_rank`、`moe_ep_rank`；开
`enable_priority_scheduling` 加 `priority`，`dp_rank is not None` 加 `dp_rank`。族名、label 集合、上报组件与
fork 逐字一致（硬规则 15）。高危写法见 monitoring-contract.md 第八节。

| 族 / 契约项 | 适用 | 源提交（ds；kimi） | 要点 |
|---|---|---|---|
| `all_gather_latency_us` `decode_bs_util` `prefill_chunk_util` `idle_batch_ratio` `dp_balance` `num_max_batchs` | 全部 | 4318fff319；147c4e45af | 计时只包住集合通信，跳过时报 0；`decode_bs_util` 分母 `max(1, …)`；`dp_balance` 社区有 DPBalanceStats 无族名 |
| `generation_time` `run_batch_time` `iter_token_process_time` | 全部 | 329df2475e；a4fbb425ab | 首 tick 起点为 0，上报前 clamp 非负 |
| `detokenizer_time` `detokenizer_to_tokenizer_time` | 全部 | 4318fff319、5283390d5d；20afda1077、094a32d638 | 跨进程量用墙钟，不用 `perf_counter` |
| `request_time_to_tokenizer_ready_seconds` `request_zmq_time_seconds` `request_waiting_time` `request_first_token_forward_time` `prompt_calculation_time` | 全部 | 4318fff319；20afda1077 | 时间戳 helper 写全 NULL / PREFILL / DECODE 分支，漏写会 `observe(None)` 打崩主循环 |
| `kvcache_transfer_time` | PD | 4318fff319、5cdab3fab5；20afda1077 | P、D 两侧都要观测，面板按 decode pod 过滤 |
| `prealloc_token_usage` | PD | 4318fff319；5fa01dfebd、2561c988df | 社区名 `pending_prealloc_token_usage`，加别名 |
| `device_cache_hit_rate` `host_cache_hit_rate` | 全部；host 要开 HiCache | d77aa7e77c | mostrecent 模式 |
| `engine_startup_time` `engine_load_weights_time` | 全部 | d77aa7e77c | 在 `init_startup_timing_summary` 取真值，K3 版硬编码 0 不抄 |
| `num_mm_requests_total` | 多模态 | 4318fff319；6dbec4171d | 构造时 `inc(0)` |
| `num_aborted_requests_total` `num_bootstrap_failed_reqs_total` `num_transfer_failed_reqs_total` `evicted_tokens_total` `encoder_num_aborted_requests_total` | 全部；PD；EPD | 51736cebf4；abort 口径 597cb83313 / b2151e080e | 社区有族缺预热，构造时 `inc(0)`；abort 计在实际生效处 |
| `cached_tokens_total{cache_source}` | L3 | 社区已有 | L3 取值 `storage_{backend}`，面板过滤 `storage_MooncakeStore` |
| `func_latency_seconds` | 全部 | 社区已有 | 挂接厂内打点位置 |
| `mm_receiver_embedding_transfer_time` `mm_receiver_waiting_requests` `mm_receiver_failed_requests_total` `mm_receiver_timeout_requests_total` | EPD（P 侧） | 4318fff319、d77aa7e77c、b92083f82f；bcf4419850 | 只在 encoder/EPD 参数打开时创建 |
| `gpu_buffer_pool_used_bytes` `gpu_buffer_pool_total_bytes` | EPD（P 侧） | 4318fff319；bcf4419850 | 同上 |
| `encoder_num_requests_total` `encoder_num_failed_requests_total` | EPD（E 侧） | f74a27875f；f55cbde731 | 社区 `EncoderMetricsCollector` 按文件 / token 计数，在它上面补厂内族名，不引入 fork 的 encode_collector.py |
| `encoder_cache_{hit,total}_{requests,bytes}_total` `encoder_cache_{req,byte}_hit_rate` | EPD（E 侧） | f74a27875f、978b678800；2c7ed60ff9 | label `source∈{workflow,transfer}`，构造时两种 source 都 `inc(0)`；978b678800 顺带改了 keep_on_gpu 行为，单独评审 |
| `encoder_cache_used_bytes` | EPD（E 侧） | kimi 2c7ed60ff9（ds tip 没有） | main-replay 契约要求，从 kimi 补 |
| `encoder_free_tokens` | EPD（E 侧） | f74a27875f；3cbf2d07f6 | 背压信号，调度据此限流 |
| `epd_transfer_requests_total{status}` `epd_transfer_total_seconds` `vit_fetch_tasks_count` `vit_fetch_duration_seconds` | EPD（E 侧） | f74a27875f | 社区只有不分状态的 `encoder_transfer_seconds` |
| `{stage}_run_batch_seconds` `_batch_size` `_batch_num_tokens` `_queue_wait_seconds` `_queue_wait_num_reqs` `_sched_bubble_seconds` | EPD（E 侧） | f74a27875f、2149ee36aa、d99f984202；2c7ed60ff9 | `BatchExecutorCollector(stage)` 生成，阶段名是前缀。ds 阶段 mm_loader / mm_process / mm_embed / mooncake_transfer；kimi 另有 mm_decode / video_decode / mm_gpu_process / vit_task。三分支和社区都没有 `mm_batch_*` 前缀，面板问到时按阶段名找 |
| `num_prefill_prealloc_queue_reqs` `per_prompt_len` `per_prompt_gen_len` | ds 面板 | 4318fff319 | 社区改名为 `num_prefill_bootstrap_queue_reqs` / `prompt_tokens_histogram` / `generation_tokens_histogram`，加 deprecated 别名 |
| `num_retractions` | K3 | kimi 147c4e45af | 随 kimi 交付迁 |
| `num_running_reqs_offline_batch` | — | kimi、glm | 两边恒 0，记「结构性不发」，不迁 |
| 日志 schema | 全部 | 59b123ee43；7bd9d768ad | 每行 `levelname` 打头加组件前缀（DPController / Detokenizer / Tokenizer）；社区 log_utils 无 levelname |
| P 侧 TTFT | PD | 395d7c6dd5、61eeed88eb；5063a923df | 社区 tokenizer_manager 对 P 侧跳过 TTFT |
| req_id trace 14 条 | 全部 | eb01cc3cba；c4b4b003d7 | 第 7 步契约逐条核对 trace 行 |
| token id dump（tokenized / padded） | 全部 | eb01cc3cba | 按开关 dump；线上逐位比对的依据 |
| 多模态图片 / 视频 hash 与 pad 值 | 多模态 | eb01cc3cba、f74a27875f、135c8de07b；671034aa57、352b57b297 | 每项 hash = `md5(model_id + url)`，视频再拼 `f"{fps:.2f}"`（ds `multimodal/task_id.py`）；EPD 路径用 `int(task_id, 16)`，两条路径得到同一 hash；pad = `MM_PAD_SHIFT_VALUE(1_000_000) + hash % 2^30` 单值填充。社区 3b932cde26 改成指纹派生 4 值轮流填充，按 fork 改回，指纹只留给缓存键 |
| AS block hash 刷新 | 多模态 + AS | 5b50d8ef91、4b2813b497；81b1cb0a41 | pad 改写 input_ids 后重算 AS block hash；`SGLANG_OPT_AS_BLOCK_HASH_RESUME` 只重算被改写之后的 block |
| 空闲期归零与心跳 | 全部 | kimi 70e19a748d、20afda1077 | 无请求时 Gauge 归零，`SGLANG_IDLE_METRIC_HEARTBEAT` 默认关 |

核对口径：DSv4.1 样例契约 assets/contract-dsv41.json（30 指标 + 5 预热），带 EPD 时
assets/contract-dsv41-main-replay.json（47 指标 + 6 预热）。表一的族在 emit 出的契约里找不到，说明交付 ref
已丢失它，先查 fork 历史再补，不能直接跳过。

## 表二 框架优化（必须带上）

「必带」10 项与交付模型无关，第 1 步直接进 pick 集。开关全部默认关（fork 默认开的改成关），发版 YAML 按交付需要开。
落点列是社区改动最频繁的文件，冲突按 L2 在社区落点重实现。

| 优化 | 源提交 | 开关 | 做了什么 | 社区现状 / 落点 |
|---|---|---|---|---|
| PD prefill 前向线程化 | ds c833093f7c + fixup fddf2169b5、bb3f9f9d93、8b463d6327 | `SGLANG_ENABLE_PREFILL_FWD_THREAD`、`_AHEAD` | 前向放 worker 线程，准入与 `process_batch_result` 和前向重叠；提交前建无竞争的 ScheduleBatch 快照；chunk finalize 推迟到 collect 之后 | 无；prefill.py、scheduler.py 社区改动多，需改写。glm 412b1862d1（`SGLANG_PF_AS_GPU_GATE`）是同思路，合成一套 |
| prefill 持续接纳 + 代价调度 + 共享内存收请求 | ds 77b5614d96 | `SGLANG_ENABLE_PREFILL_CONTINUOUS_ADMISSION`、`_COST_SCHEDULING`、`SGLANG_ENABLE_REQUEST_SHM_RING` | forward 期间继续接纳；在线拟合 step 代价按未命中代价排序加 aging；C++ 线程收请求经共享内存 ring 分发各 rank（ITPS 1.54M→2.49M） | 无；整栈迁 |
| detokenizer 按目标分组发送 | ds 52ecc0fffe | `SGLANG_OPENAI_CONVERT_THREADS` | 高 QPS 下输出链路不再积压 | 社区 multi_tokenizer_mixin 仍逐个分发 |
| xgrammar rollback 与 spec 树遍历 host 开销 | ds d46eb2dae5 | — | 降低 rollback 与 traverse_tree 的 CPU 时间 | 无 |
| 链式投机 grammar bitmask 多线程填充 | ds 7c4d77e2a9 | `SGLANG_SPEC_GRAMMAR_CHAIN_FAST_PATH`、`_FILL_THREADS` | bitmask 多线程填充 + HostMaskRing | 无；fork 默认开，迁时改关 |
| 工具 schema 校验缓存 | ds fe1661844c | `SGLANG_PARALLEL_TOKENIZE_*` | `check_schema` 结果按摘要 LRU 缓存，多 HTTP worker 经 /tmp 标记共享（300 工具 2.4s 只付一次）；grammar 同轮入队 | 社区已有长 prompt 并行 tokenize，只迁 grammar 部分 |
| MTP decode xgrammar rollback 截断 | kimi b82e32bb3f | — | 修 rollback 截断错误 | 无 |
| scheduler 并行拉起 + NUMA 绑核 | kimi 9d8f6bfcdc | `SGLANG_PARALLEL_SCHEDULER_LAUNCH`、`SGLANG_ONE_VISIBLE_DEVICE_PER_PROCESS`、`SGLANG_CRASH_ON_NUMA_BIND_FAILURE` | 缩短启动；按 GPU 所在 NUMA 绑核绑内存 | 无 |
| FakeKV 日志惰性格式化 | glm 750d960a97、ds 0873a9a9f3 | — | debug f-string 改惰性格式化，省 scheduler CPU | 无；直接迁 |
| 越界与 int32 溢出加固 | ds 8f01ed7720 | — | int64 偏移、amax8_varlen 夹紧、MegaMoE 超上限首次告警 | 单拆通用部分 |

按条件带（交付模型或特性命中就带，不再问）：

| 条件 | 优化 | 源提交 | 开关 / 要点 |
|---|---|---|---|
| PP | 按计算量切 prefill chunk + 在线校准 | kimi 3a31cf4a0e、75cecda240 | `SGLANG_DYNAMIC_CHUNKING_COST_MODEL`；每阶段 `k_g·x + k_e·(L+x) + k_a·x·(L+0.5x)` 等工作量切分；社区只有按实测延迟拟合的 DynamicChunkSizer |
| PP | 短 extend 尾部切小 chunk 让各 stage 并行 | kimi d71cf8991b、55364e7646 | `SGLANG_PP_TAIL_SPLIT_MIN_CHUNK`（默认 0 关）、`_MAX_REQS` |
| PP | 各 stage 只读本 stage 权重 | kimi 5738f49446 | `SGLANG_ENABLE_PP_WEIGHT_FILTER` |
| PP + mamba/KDA | 各 rank 池大小 all-reduce MIN | kimi 8d4544974c | BUGFIX，必带 |
| Blackwell block-fp8 | dense linear 走 MXFP8 DeepGEMM | ds b029ecea99 | `SGLANG_OPT_BLOCK_FP8_MXFP8_DEEPGEMM`，不支持 shape 回落 FlashInfer |
| W4A4 MegaMoE | FP4 expert down-GEMM group-size fallback | ds 583c5aac5b | 只迁 fallback 部分 |
| prefill CP | CP 出口只 gather 每请求最后 token；embedding reduce-scatter | ds 2099e8a901、220b580d2d | `SGLANG_FUSE_CP_LAST_TOKEN_GATHER`、`SGLANG_FUSE_CP_EMBED_REDUCE_SCATTER` |
| 投机解码 | verify logits cast 走 triton；decode last_tokens pinned 非阻塞 H2D | ds 990b4d8b79、2fcff3e0c8 | `SGLANG_OPT_LOGITS_CAST_TRITON` |
| SWA | 一步内窗口驱逐合批 | ds 3cf7e9ed61 | `SGLANG_OPT_SWA_EVICT_BATCH`，fork 默认开，迁时改关 |
| MegaMoE decode | block M remap | ds 4011adafe3 | `SGLANG_OPT_DEEPGEMM_MEGA_MOE_DECODE_BLOCK_M_REMAP` |
| DeepGEMM masked MoE | decode block M 可调 | kimi a7d52fe10b | `SGLANG_DEEPGEMM_MASKED_BLOCK_M` |
| flashinfer / trtllm 后端 | workspace 懒分配 | kimi 31c1c0a400 | `SGLANG_LAZY_ATTN_WORKSPACE`、`SGLANG_FLASHINFER_WORKSPACE_SIZE` |
| DP attention + MTP | 静态同步界跳过 all-gather | kimi 49d6bdfe26 | `SGLANG_SCHEDULER_SKIP_ALL_GATHER`、`SGLANG_DP_STATIC_SYNC_BOUND` |
| paged 分配器 | free_group 去 GPU 同步 | kimi 8a0710cc53 | 改默认路径无开关，需实测后再带 |
| trtllm MLA | 输出 buffer zeros 修 NaN；prefill LSE 归一到自然对数 | kimi 57b6c6e06f、83ea3241d7 | BUGFIX，用到该后端必带 |
| KDA 模型 | FlashKDA / CuTe kernel 与预填充优化 | kimi d260875f9d、ef565a9a0c、a39f854b5e、e54921cd58、c9f1a77ae7、94350ad5a0 | `SGLANG_OPT_FLASH_KDA_CUTE`；受益 kimi_k3 / kimi_linear / bailing_moe_v3 / glm5_next |
| MLA DCP / DSA | w_vc 提前到 a2a 前、a2a 打包融合、top-k v2 等 | kimi e8906af6e1、18b13e2679、a75a676584、248829f925、ec72176e93、f55295d70d、f482b47162、67817595b5；BUGFIX 03f3abb54c、8fe239bcc3 | 社区落点不同需改写；BUGFIX 两笔用到 DSA 就带 |
| MX2 编码 MoE | 直接走 MX2 DeepGEMM，palette table 从 config 传 | kimi 22d5e09760、1f676b01b5 | 依赖 DeepGEMM 版本 |
| EPD | 本轮拉 embedding、合并 all_gather、直接 H2D、view 拼接、pad 在 int64 array 上做 | ds 4b2813b497、53044dfa8f、2a342de4af | `SGLANG_EPD_PULL_WAIT_MS` 等，P 侧 TTFT q50 1212→1027ms；53044dfa8f 修并发串图，开 VIEW_CONCAT 必带 |
| AS | 压测脚本与 `/clear_all_cache`；PP 匹配一致性 | glm 40796b7fcf；kimi 9bbf3a6ae3 等 6 笔 | 随 AS 栈 |

## 表三 组合特性开启经验（争取，不保证）

社区 Day0 版本通常只单独验过每个特性，CP、EP、MegaMoE、DSpark、DP / fake-dp、PD、EPD、AS 叠在一起时会出下面这些问题。
全部来自 ds 分支。

| 组合 | 叠加后的问题 | fork 做法 / 开启要点 | 源提交 |
|---|---|---|---|
| CP + 视觉 | CP extend 直接调 `model.model`，绕过多模态合并，图像特征丢失 | CP 切分前先合并 mm embedding，image hash pad id 映射回 image_token_id；PP + vision 仍不支持 | 207a80780e |
| CP + EPD | `SGLANG_ENCODER_TP0_ONLY_RECEIVE=1` 时同批混远端与本地 ViT 请求，rank0 TypeError、其余 CP rank 卡 NCCL broadcast | 按来源分组 embed，再按 token 位置拼回 | 802bec0a22 |
| CP + DP | 每个 DP 组独立 CP 切分 | 要求 `tp_size % dp_size == 0`；dp>1 仍属实验 | edfd9aef2b |
| prefill CP + DSpark（PD） | draft head 与 CP 切分冲突 | draft 跑在非 CP 的 D 侧，P 侧 aux-hidden 在模型边界 gather；D 侧 CP=1，P/D 的 DSpark block size 与 TP 一致 | edfd9aef2b |
| CP + MegaMoE | token 对齐、A2A padding、空 extend logits、VL 路由各自出错 | CP token 对齐、A2A CP padding、空 extend 保护、VL vision 路由；deep_gemm 固定版本并配 JIT cache | 583c5aac5b |
| MegaMoE 无 CP（tp4 / ep4 / dp1） | token 数非 4 倍数（含 warmup 1 token）device-side assert | 行 pad 到 attn_tp_size 倍数，padded 行映射到 dummy slot，metadata 按真实行数 | d7c6a0ed29 |
| MegaMoE + 大 chunk / CP | 每 rank token 超上限时静默退回非 MegaMoE 路径 | 首次超限打 warning；按 chunk / cp 算好上限 | 8f01ed7720 |
| CP 通信 + persistent GEMM | NCCL kernel 抢 SM，copy-engine all-gather 在 cp4 无收益 | 对称缓冲直写 + cuMemcpyAsync + cuStreamBatchMemOp 信号，不占 SM；cp4 if65536 +0.6%~1%，默认关 | ef36de686b、522daf8f52 |
| CP 尾层 | 尾层 gather、元数据同步拖慢小请求 | 出口只 gather 最后 token、尾层位置一次 gather、元数据 CPU 侧算、去同步 | 2099e8a901、e10a5b3c0e |
| CP + 1M 上下文 | cp8 + chunk 65536 时 indexer 一次申请 20 GiB logits，8 rank 同时 OOM | 按请求按 1 GiB 预算分片打分；提前释放大张量 | bff2673c98、0845fd13f6 |
| CP + AS | AS 读回 HBM 在 N 个 CP rank 上冗余 N 倍 | 每 rank 只读 1/N，其余经 NVLink 互拉（`SGLANG_ENABLE_AS_READ_DIFFUSE`，默认关） | 6ab7e448be |
| DSpark + mega attention | fused-o 不覆盖 target-verify；verify / draft 与 decode 过分配下 IMA；verify 行超 DeepGEMM 稀疏行长上限触发 assert | fused-o 扩到 target-verify；镜像装带 fused-o 的 FlashMLA，缺失时逐层静默失效（日志 "stays unfused"）；行长截断到上限 | 9ef9d7caf5、e96afc98ef、3adf3d0763 |
| PD + DSpark 显存 | P 侧加载完整 MoE draft，KV 池被挤小；新权重 block 尺寸下 fp8 优化静默不生效 | P 只留 ctx-KV commit 所需权重，KV 池计算前释放其余；P 每卡 KV +1.18 GB、D +0.99 GB | cfe8b47a99 |
| SWA replay + CP + DSpark | bounded-replay 只许 dp1，与 DSpark aux 冲突 | 放开 dp1（含 prefill CP），tail 行写回全布局；mooncake RDMA 分配器不接受 expandable_segments | 05783ab6e4 |
| fake-dp 同机多实例 | 固定 nccl 端口冲突；负载快照按 dp_size=1 建槽，负载感知路由失效 | 端口按副本号偏移；槽数取 `max(dp_size, fake_dp_size)`；SWA 只拒绝真 DP>1 | 5d8f584597、5471414649 |
| 真 DP + PD | P 没按 attention DP rank 注册，请求卡 Bootstrapping；注册阻塞调度线程 | 按 attn_dp_rank 注册；后台线程批量提交（默认关） | 74add47ca2、b86ac73051 |
| fake-dp + engram 大表 | 每副本各存一份 engram 表 | N 实例切到 N×tp 卡共享（cuMemCreate + pidfd_getfd），cp4 fake-dp2 每卡 47.3→23.6 GiB；需同 PID namespace 与 CAP_SYS_PTRACE | b71374111a |
| fake-P / fake-D 压测 | chunked prefill 泄漏 KV，warmup / health 进 radix | 所有 chunk 完成再释放 KV，内部请求跳过 radix | a58a03d5e2 |
| EPD + PD 并发 | 零拷贝拼接下 landing pool 所有权没转移，并发串图；task_results 缺失直接 400 | 所有权随对象转移，H2D 完成再归还（ChartQA 0.653→0.80）；不可用时回退本地编码（默认开） | 53044dfa8f、2a342de4af |

### 攻坚流程（第 5.5 步）

1. 前提：表一、表二已重放，第 5 步门禁与第 7 步契约通过。
2. 按交付组合（从发版 YAML 取 CP / EP / MegaMoE / DSpark / DP / PD / EPD / AS 开关）在远端起 E/P/D，先单特性、再两两、再全开，记下第一个起不来或结果不对的组合。
3. 卡点对照本表：命中的行按「源提交」从 fork pick 或按 L2 重实现，社区已有等价修复的写 L9 证据；没命中的在社区 issue / PR 里搜同类修复，再自己定位。
4. 每解一个卡点重跑该组合的冒烟与精度，结果写进分类清单 evidence。
5. 时间到或卡点需要大改时停下，写进报告「未完成项」：组合、现象、已知原因、下一步。不阻塞 CR 和镜像。
