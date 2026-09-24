"""循环运行 crawl+export,直到导出语料累计目标数量的合格评论。

每轮:crawl(从推荐流发现 feed_limit 篇新帖并采集)→ export(按当前门槛过滤)→
统计导出语料中的合格评论总数;达标即停。空轮(没采到新合格评论)或风控提前
结束时自动冷却再战;error 笔记由 crawl 自动重试。

用法:python collect_until.py --target 100
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from xhs_corpus.config import Config
from xhs_corpus.export import export_notes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--target", type=int, default=100, help="目标合格评论总数(默认 100)")
    ap.add_argument("--max-rounds", type=int, default=60, help="最大轮数上限(默认 60)")
    ap.add_argument("--cooldown", type=float, default=960.0,
                    help="空轮/风控后的冷却秒数(默认 960 = 16 分钟)")
    args = ap.parse_args()
    if args.target < 1 or args.max_rounds < 1:
        ap.error("--target 与 --max-rounds 必须为正数")

    cfg = Config.load()
    print(
        f"目标 {args.target} 条 | 门槛:帖子赞≥{cfg.min_note_likes} 评论赞≥{cfg.min_comment_likes}"
        f" | 每轮 {cfg.feed_limit} 篇 | top_k={cfg.top_k}",
        flush=True,
    )
    prev = 0
    try:  # 先导出一次拿当前基数,重启进程后增量才不会把库存算成本轮新增
        prev = export_notes(
            cfg.db_path, cfg.export_out,
            top_k=cfg.top_k, min_comment_likes=cfg.min_comment_likes,
        )["comments"]
        print(f"当前库存合格评论 {prev} 条", flush=True)
    except Exception:
        pass
    for rnd in range(1, args.max_rounds + 1):
        print(f"\n=== 第 {rnd}/{args.max_rounds} 轮 ===", flush=True)
        rc = subprocess.call([sys.executable, "-X", "utf8", "-m", "xhs_corpus", "crawl"])
        if rc == 130:  # 手动中断,整体停止
            print("已手动中断,退出。")
            return 130
        stats = export_notes(
            cfg.db_path, cfg.export_out,
            top_k=cfg.top_k, min_comment_likes=cfg.min_comment_likes,
        )
        total, added = stats["comments"], stats["comments"] - prev
        prev = total
        print(f">>> 累计合格评论 {total}/{args.target}(本轮 +{added})", flush=True)
        if total >= args.target:
            print("达标,停止。")
            return 0
        if rc != 0 or added == 0:
            print(f"本轮无新数据或异常退出(rc={rc}),冷却 {args.cooldown / 60:.0f} 分钟…", flush=True)
            time.sleep(args.cooldown)
        else:
            time.sleep(60)
    print(f"达到最大轮数,累计 {prev}/{args.target}。")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
