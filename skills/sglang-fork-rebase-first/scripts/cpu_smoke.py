#!/usr/bin/env python3
"""第二道门：不占 GPU，在交付镜像里按真实启动参数走一遍各角色的指标构造路径。

每个角色（P / D / E）按发版 YAML 的真实启动行解析 ServerArgs，再按线上进程分组调用
真实的 collector 构造函数，导出注册到 prometheus 的指标族；E 角色另外列出 encoder
FastAPI 的路由表。同一进程内重复注册（DuplicateTimeseries）、参数不认、构造抛错都会
直接暴露，不用等到起服务。

    python3 cpu_smoke.py --role D --cmd cmd_decode.txt --model-path /ssd2/models/... \
        --baseline ds_decode_families.txt

--cmd 文件第一行是 `python3 -m sglang.launch_server ...` 的完整启动行（JSON 参数要带引号）。
--baseline 是同角色线上基线 pod 的指标族名（每行一个，`_total` 后缀可有可无）；给了就把
「基线有、冒烟没注册」的族列为缺口。只能在交付镜像里跑，镜像里的 sglang 才是被测代码。
退出码 0 = 所有构造步骤成功且缺口为空。
"""

from __future__ import annotations

import argparse
import json
import shlex
import traceback
import types
from pathlib import Path

from prometheus_client import REGISTRY
from prometheus_client.metrics import MetricWrapperBase


def registered_families() -> set[str]:
    """当前进程 REGISTRY 里的指标族名，去掉 Counter 的 `_total` 后缀。"""
    return {
        collector._name.removesuffix("_total")
        for collector in list(REGISTRY._collector_to_names)
        if isinstance(collector, MetricWrapperBase)
    }


def run_process(result: dict, process: str, steps: list) -> None:
    """模拟一个线上进程：依次执行构造步骤，结束后清空 REGISTRY 再进下一个进程。

    进程内不清空，这样同一进程里两处注册同名指标（PR 26/N、29/N 那类崩溃）才会复现。
    """
    for name, fn in steps:
        key = f"{process}/{name}"
        try:
            fn()
            result["steps"][key] = "ok"
        except Exception as exc:  # noqa: BLE001 - 每个构造失败都要报出来
            result["steps"][key] = f"{type(exc).__name__}: {exc}"
            result["tracebacks"][key] = traceback.format_exc(limit=6)
    families = registered_families()
    result["families_by_process"][process] = sorted(families)
    result["families"] = sorted(set(result["families"]) | families)
    for collector in list(REGISTRY._collector_to_names):
        if isinstance(collector, MetricWrapperBase):
            REGISTRY.unregister(collector)


def prepare_argv(
    launch_line: str, model_path: str, draft_model_path: str | None, ib_device: str | None
) -> list[str]:
    """取 launch_server 之后的参数，换成本机权重路径和 IB 设备，强制 --device cuda。

    draft 权重没单独给时沿用目标权重（MTP 与目标共用 checkpoint 的情形）。
    """
    argv = shlex.split(launch_line)
    argv = argv[argv.index("sglang.launch_server") + 1 :]
    replacements = {
        "--model-path": model_path,
        "--speculative-draft-model-path": draft_model_path or model_path,
    }
    for flag, path in replacements.items():
        if flag in argv:
            argv[argv.index(flag) + 1] = path
    if ib_device and "--disaggregation-ib-device" in argv:
        argv[argv.index("--disaggregation-ib-device") + 1] = ib_device
    return argv + ["--device", "cuda"]


def fake_gpu(major: int, minor: int, count: int) -> None:
    """没有驱动时让 ServerArgs 的硬件校验按目标卡走（serving_hook / mega_moe_hook / model_hook）。"""
    import torch

    from sglang.srt.runtime_context import override_platform

    torch.cuda.get_device_capability = lambda device=None: (major, minor)
    torch.cuda.device_count = lambda: count
    sm = major * 10 + minor
    override_platform(
        is_cuda=True,
        is_sm90=sm == 90,
        is_sm100=sm == 100,
        is_sm100_or_sm110=sm in (100, 110),
        is_blackwell=major >= 10,
        device_sm=sm,
        device_capability=(major, minor),
    ).install()


def smoke_prefill_decode(result: dict, server_args) -> None:
    """P / D：scheduler、tokenizer、detokenizer 三个进程各自的 collector。"""
    from sglang.srt.observability import metrics_collector as mc

    def scheduler():
        ctx = mc.SchedulerMetricsCollector.init_new(
            server_args=server_args,
            enable_priority_scheduling=server_args.enable_priority_scheduling,
            enable_lora=False,
            enable_hierarchical_cache=server_args.enable_hierarchical_cache,
        )
        result["scheduler_labels"] = ctx.collector.labels

    def radix_cache():
        from sglang.srt.layers.dp_attention import is_dp_attention_enabled
        from sglang.srt.runtime_context import get_parallel

        mc.RadixCacheMetricsCollector(
            labels=mc.radix_cache_metric_labels(
                "RadixCache", get_parallel(), is_dp_attention_enabled()
            )
        )

    def mooncake_module():
        import sglang.srt.disaggregation.mooncake.conn  # noqa: F401 模块级计数器

    def mm_receiver():
        from sglang.srt.metrics.encode_collector import MMReceiverMetricsCollector

        labels = {**result["scheduler_labels"], "mm_transfer_mode": "mooncake"}
        MMReceiverMetricsCollector(labels=labels).set_waiting_requests(0)

    def http_layer():
        from sglang.srt.observability.func_timer import enable_func_timer
        from sglang.srt.observability.http_request_metrics import init_http_request_metrics

        enable_func_timer()
        init_http_request_metrics()

    def tokenizer():
        mc.TokenizerMetricsCollector(server_args=server_args, labels=mc.tokenizer_metric_labels())

    def cpu_monitor(component: str):
        from sglang.srt.observability.cpu_monitor import start_cpu_monitor_thread

        start_cpu_monitor_thread(component)

    def detokenizer():
        mc.DetokenizerMetricsCollector(labels={"model_name": "m", "node_rank": "0", "dp_rank": "0"})

    run_process(result, "scheduler", [
        ("scheduler", scheduler),
        ("radix_cache", radix_cache),
        ("mooncake_module", mooncake_module),
        ("mm_receiver", mm_receiver),
    ])
    run_process(result, "tokenizer", [
        ("http_layer", http_layer),
        ("tokenizer", tokenizer),
        ("cpu_monitor", lambda: cpu_monitor("tokenizer")),
    ])
    run_process(result, "detokenizer", [
        ("cpu_monitor", lambda: cpu_monitor("detokenizer")),
        ("detokenizer", detokenizer),
    ])


def smoke_encoder(result: dict, server_args) -> None:
    """E：rank 0、无 DP 的 encoder 进程，EncodeWorkflow 持有 VitFetchCollector。"""
    from sglang.srt.disaggregation import encode_collector as aiak
    from sglang.srt.disaggregation.encoder import http_server
    from sglang.srt.observability.metrics_collector import EncoderMetricsCollector

    http_server.encoder = types.SimpleNamespace(rank=0)
    labels = {"model_name": server_args.served_model_name}
    run_process(result, "encoder", [
        ("encoder_runtime", lambda: EncoderMetricsCollector({**labels, "dp_rank": "0"})),
        ("encoder_http", http_server._init_aiak_http_collectors),
        ("aiak_encoder", lambda: aiak.EncoderMetricsCollector(labels=labels)),
        ("vit_task_stage", lambda: aiak.BatchExecutorCollector("vit_task", labels=labels)),
        ("workflow_vit_fetch", lambda: aiak.VitFetchCollector(labels=labels)),
    ])
    result["routes"] = sorted(getattr(route, "path", "") for route in http_server.app.routes)


def read_baseline(path: str) -> set[str]:
    """基线文件每行一个名字；空文件多半是抓取失败（curl 出错但管道仍写出了文件），直接拒收。"""
    names = set(Path(path).read_text(encoding="utf-8").split())
    if not names:
        raise SystemExit(f"{path} 是空的，基线抓取失败，重抓后再跑")
    return names


def main() -> int:
    """入口：解析真实启动行，按角色跑构造步骤，与基线比对后打印 SMOKE_JSON。"""
    parser = argparse.ArgumentParser(description="第二道门：CPU 上的指标构造冒烟")
    parser.add_argument("--role", required=True, choices=["P", "D", "E"])
    parser.add_argument("--cmd", required=True, help="首行为 launch_server 启动行的文件")
    parser.add_argument("--model-path", required=True, help="本机权重目录，只读 config")
    parser.add_argument("--draft-model-path", help="draft 权重目录，不给就沿用 --model-path")
    parser.add_argument("--ib-device", help="替换 --disaggregation-ib-device，取本机 ibv_devices 里有的")
    parser.add_argument("--capability", default="10.0", help="假装的 GPU 计算能力，B200=10.0，H20=9.0")
    parser.add_argument("--gpu-count", type=int, default=8)
    parser.add_argument("--baseline", help="同角色线上基线的指标族名，每行一个")
    parser.add_argument("--baseline-routes", help="E 角色基线路由，每行一个")
    args = parser.parse_args()

    major, minor = (int(part) for part in args.capability.split("."))
    fake_gpu(major, minor, args.gpu_count)

    from sglang.srt.runtime_context import SpawnRanks, get_observability, publish
    from sglang.srt.server_args import prepare_server_args

    launch_line = Path(args.cmd).read_text(encoding="utf-8").splitlines()[0]
    argv = prepare_argv(launch_line, args.model_path, args.draft_model_path, args.ib_device)
    server_args = prepare_server_args(argv)
    publish(
        server_args,
        role="encoder" if args.role == "E" else "scheduler",
        ranks=SpawnRanks(world_rank=0, gpu_id=0),
    )
    if not get_observability().enable_metrics:
        print(f"{args.role}: 启动行没开 --enable-metrics，线上这个角色不会导出任何指标")
        return 1

    result = {"role": args.role, "steps": {}, "tracebacks": {}, "families": [], "families_by_process": {}}
    if args.role == "E":
        smoke_encoder(result, server_args)
    else:
        smoke_prefill_decode(result, server_args)

    if args.baseline:
        baseline = {name.removesuffix("_total") for name in read_baseline(args.baseline)}
        result["baseline_gap"] = sorted(baseline - set(result["families"]))
    if args.baseline_routes:
        result["routes_gap"] = sorted(read_baseline(args.baseline_routes) - set(result.get("routes", [])))

    print("SMOKE_JSON " + json.dumps(result, ensure_ascii=False, default=str))
    failed = [key for key, state in result["steps"].items() if state != "ok"]
    gaps = result.get("baseline_gap", []) + result.get("routes_gap", [])
    for key in failed:
        print(f"FAIL {key}: {result['steps'][key]}")
    for name in gaps:
        print(f"GAP {name}")
    if args.role == "E" and not args.baseline_routes:
        print("E: 没给 --baseline-routes，路由未核对")
    print(f"{args.role}: {len(result['families'])} 个指标族，失败步骤 {len(failed)}，缺口 {len(gaps)}")
    return 1 if failed or gaps else 0


if __name__ == "__main__":
    raise SystemExit(main())
