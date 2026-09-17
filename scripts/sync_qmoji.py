#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sync_qmoji.py — 把 raw/emoji-resource/ 里的最新 QQNT 表情资源整理进 res/ 和 mapping.json。

数据源与映射规则（由现有仓库内容反推并逐字节校验过）
----------------------------------------------------
条目来源   raw/emoji-resource/face_config.json  ->  "sysface" 数组
  emojiId    = QSid
  describe   = QDes
文件来源
  thumb.png  <- sysface_res/static/s{QSid}.png                       （必需）
  apng.png   <- sysface_res/apng/s{QSid}.png                         （若存在）
  lottie.json<- qlottie/{AniStickerPackId}/{AniStickerId}/{AniStickerId}.json
                 （仅当 AniStickerType ∈ {1,2,3} 且文件存在）
emojiType
  0 = 只有 thumb.png
  1 = thumb.png + apng.png
  2 = thumb.png + apng.png + lottie.json

只写发生变化的文件（按 md5 比对），并在控制台给出新增/更新/未变化/移除的统计。

用法
----
  python scripts/sync_qmoji.py                 # 从仓库根目录运行，实际写入
  python scripts/sync_qmoji.py --dry-run       # 只打印将要发生的改动
  python scripts/sync_qmoji.py --prune         # 删除配置中已不存在 res/<id>
  python scripts/sync_qmoji.py --lottie-variants   # 额外导出多形态 lottie 变体
  python scripts/sync_qmoji.py --lottie-primary largest   # 占位主动画时改用最大变体
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from collections import Counter

# AniStickerType 中带 lottie 动画的类型：
#   1 = 超级表情，2 = 骰子/猜拳类，3 = 大表情（划龙舟等）
LOTTIE_TYPES = ("1", "2", "3")

# 期望的 res/<id> 顶层文件名
FILE_THUMB = "thumb.png"
FILE_APNG = "apng.png"
FILE_LOTTIE = "lottie.json"


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: str):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def log(msg: str, quiet: bool = False) -> None:
    if not quiet:
        print(msg, flush=True)


# --------------------------------------------------------------------------- #
# 扫描 raw 资源
# --------------------------------------------------------------------------- #
def index_qlottie(raw: str) -> dict:
    """返回 {(pack, sticker, filename): 绝对路径}，覆盖 qlottie/<pack>/<sticker>/*.json。"""
    root = os.path.join(raw, "qlottie")
    index = {}
    if not os.path.isdir(root):
        return index
    for pack in os.listdir(root):
        pack_dir = os.path.join(root, pack)
        if not os.path.isdir(pack_dir):
            continue
        for sticker in os.listdir(pack_dir):
            sticker_dir = os.path.join(pack_dir, sticker)
            if not os.path.isdir(sticker_dir):
                continue
            for name in os.listdir(sticker_dir):
                if name.lower().endswith(".json"):
                    index[(pack, sticker, name)] = os.path.join(sticker_dir, name)
    return index


def index_sysface(raw: str) -> tuple[set, set]:
    """返回 (static 可用 id 集合, apng 可用 id 集合)。"""
    def scan(sub):
        d = os.path.join(raw, "sysface_res", sub)
        out = set()
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.startswith("s") and f.lower().endswith(".png"):
                    try:
                        out.add(int(f[1:-4]))
                    except ValueError:
                        pass
        return out
    return scan("static"), scan("apng")


def build_entries(raw: str, lottie_primary: str = "base"):
    """读 face_config.json，产出期望的条目列表。"""
    cfg = read_json(os.path.join(raw, "face_config.json"))
    sysface = cfg.get("sysface", [])
    qlottie = index_qlottie(raw)
    static_ids, apng_ids = index_sysface(raw)

    entries = []
    warnings = []
    seen = set()

    for e in sysface:
        sid = str(e.get("QSid", "")).strip()
        if not sid.isdigit():
            warnings.append("跳过非法 QSid：%r" % e.get("QSid"))
            continue
        if sid in seen:
            warnings.append("face_config.json 中 QSid 重复，已忽略后续项：%s" % sid)
            continue
        seen.add(sid)

        emoji_id = int(sid)
        if emoji_id not in static_ids:
            warnings.append("%s：缺少 sysface_res/static/s%s.png，已跳过" % (sid, sid))
            continue

        pack = str(e.get("AniStickerPackId", "")).strip()
        sticker = str(e.get("AniStickerId", "")).strip()
        atype = str(e.get("AniStickerType", "")).strip()

        thumb = os.path.join(raw, "sysface_res", "static", "s%s.png" % sid)
        apng = os.path.join(raw, "sysface_res", "apng", "s%s.png" % sid) \
            if emoji_id in apng_ids else None

        lottie = None
        variants = []
        if atype in LOTTIE_TYPES and pack and sticker:
            base = qlottie.get((pack, sticker, "%s.json" % sticker))
            if base:
                prefix = "%s_" % sticker
                variants = sorted(
                    (n, p) for (pk, st, n), p in qlottie.items()
                    if (pk, st) == (pack, sticker) and n.startswith(prefix)
                )
                lottie = base
                if lottie_primary == "largest" and variants:
                    biggest = max(variants, key=lambda kv: os.path.getsize(kv[1]))
                    if os.path.getsize(biggest[1]) > os.path.getsize(base):
                        lottie = biggest[1]
            else:
                warnings.append(
                    "%s：AniStickerType=%s 但 qlottie/%s/%s/%s.json 不存在，退化为静态表情"
                    % (sid, atype, pack, sticker, sticker)
                )

        emoji_type = 2 if lottie else (1 if apng else 0)

        entries.append({
            "emojiId": sid,
            "describe": e.get("QDes", ""),
            "emojiType": emoji_type,
            "_thumb": thumb,
            "_apng": apng,
            "_lottie": lottie,
            "_variants": variants,
            "_pack": pack,
            "_sticker": sticker,
            "_atype": atype,
        })

    entries.sort(key=lambda x: int(x["emojiId"]))

    # 多形态表情：主 lottie 明显小于变体时给个提示，避免误用占位动画
    for en in entries:
        if en["_variants"]:
            base_size = os.path.getsize(en["_lottie"])
            biggest = max(os.path.getsize(p) for _, p in en["_variants"])
            if base_size * 4 < biggest:
                warnings.append(
                    "%s：主 lottie %s 仅 %d 字节，远小于最大变体 %d 字节，可能是占位动画"
                    "（可用 --lottie-primary largest 改用最大变体，或用 --lottie-variants 全量导出）"
                    % (en["emojiId"], os.path.basename(en["_lottie"]), base_size, biggest)
                )

    # 统计信息：有资源但已不在配置里的"孤儿" id
    orphans = sorted(static_ids - {int(e["emojiId"]) for e in entries})
    return entries, warnings, orphans


# --------------------------------------------------------------------------- #
# 同步
# --------------------------------------------------------------------------- #
def sync_file(src: str, dst: str, stats: Counter, applied: list, dry_run: bool) -> None:
    """把 src 复制到 dst，仅当内容不同。"""
    if not os.path.exists(dst):
        action = "新增"
        stats["added_files"] += 1
    elif md5(src) != md5(dst):
        action = "更新"
        stats["updated_files"] += 1
    else:
        stats["unchanged_files"] += 1
        return
    applied.append("%s %s" % (action, os.path.relpath(dst)))
    if not dry_run:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)


def remove_path(path: str, stats: Counter, applied: list, dry_run: bool, is_dir: bool) -> None:
    applied.append("移除 %s" % os.path.relpath(path))
    stats["removed_files"] += 1
    if not dry_run:
        if is_dir:
            shutil.rmtree(path)
        else:
            os.remove(path)


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    repo = os.path.dirname(here)

    ap = argparse.ArgumentParser(description="同步 raw/emoji-resource 到 res/ 与 mapping.json")
    ap.add_argument("--raw", default=os.path.join(repo, "raw", "emoji-resource"),
                    help="QQNT 表情原始资源目录")
    ap.add_argument("--res", default=os.path.join(repo, "res"), help="输出资源目录")
    ap.add_argument("--mapping", default=os.path.join(repo, "mapping.json"), help="映射表路径")
    ap.add_argument("--dry-run", action="store_true", help="只打印将要发生的改动，不写盘")
    ap.add_argument("--prune", action="store_true",
                    help="删除 face_config.json 中不再存在的 res/<id> 目录及其映射条目")
    ap.add_argument("--lottie-variants", action="store_true",
                    help="把多形态表情的 lottie 变体一并导出到 res/<id>/lottie/")
    ap.add_argument("--lottie-primary", choices=("base", "largest"), default="base",
                    help="多形态表情用哪个动画作为 lottie.json："
                         "base=<id>.json（默认，与贴纸同名，可能是占位动画）；"
                         "largest=体积最大的变体")
    ap.add_argument("--strict", action="store_true", help="出现警告时以退出码 1 结束")
    ap.add_argument("-q", "--quiet", action="store_true", help="只输出汇总行")
    args = ap.parse_args()

    if not os.path.isdir(args.raw):
        print("错误：找不到原始资源目录 %s" % args.raw, file=sys.stderr)
        return 2
    face_config = os.path.join(args.raw, "face_config.json")
    if not os.path.exists(face_config):
        print("错误：找不到 %s" % face_config, file=sys.stderr)
        return 2

    entries, warnings, orphans = build_entries(args.raw, args.lottie_primary)

    # 现有 mapping / res
    old_mapping = []
    if os.path.exists(args.mapping):
        old_mapping = read_json(args.mapping)
    old_by_id = {str(m["emojiId"]): m for m in old_mapping}
    old_dirs = set()
    if os.path.isdir(args.res):
        old_dirs = {d for d in os.listdir(args.res) if os.path.isdir(os.path.join(args.res, d))}

    new_ids = {e["emojiId"] for e in entries}
    stats = Counter()
    applied = []

    # ---- 资源文件 ----
    for en in entries:
        emoji_id = en["emojiId"]
        out_dir = os.path.join(args.res, emoji_id)
        expected = {FILE_THUMB}
        if en["emojiType"] >= 1:
            expected.add(FILE_APNG)
        if en["emojiType"] == 2:
            expected.add(FILE_LOTTIE)

        if emoji_id not in old_dirs:
            stats["added_emojis"] += 1
        elif emoji_id in old_by_id and old_by_id[emoji_id] != {
                "emojiId": en["emojiId"], "describe": en["describe"], "emojiType": en["emojiType"]}:
            stats["updated_emojis"] += 1
        else:
            stats["unchanged_emojis"] += 1

        sync_file(en["_thumb"], os.path.join(out_dir, FILE_THUMB), stats, applied, args.dry_run)
        if en["_apng"]:
            sync_file(en["_apng"], os.path.join(out_dir, FILE_APNG), stats, applied, args.dry_run)
        if en["_lottie"]:
            sync_file(en["_lottie"], os.path.join(out_dir, FILE_LOTTIE), stats, applied, args.dry_run)

        if args.lottie_variants:
            for name, path in en["_variants"]:
                sync_file(path, os.path.join(out_dir, "lottie", name), stats, applied, args.dry_run)

        # 清理 res/<id> 顶层不该存在的文件（例如类型降级后遗留的 lottie.json）
        if os.path.isdir(out_dir):
            for f in sorted(os.listdir(out_dir)):
                p = os.path.join(out_dir, f)
                if os.path.isfile(p) and f not in expected:
                    remove_path(p, stats, applied, args.dry_run, is_dir=False)
            extra = os.path.join(out_dir, "lottie")
            if os.path.isdir(extra) and not args.lottie_variants:
                remove_path(extra, stats, applied, args.dry_run, is_dir=True)

    # ----  pruning ----
    stale = sorted((old_dirs - new_ids), key=lambda x: int(x) if x.isdigit() else 0)
    if stale:
        if args.prune:
            for d in stale:
                remove_path(os.path.join(args.res, d), stats, applied, args.dry_run, is_dir=True)
        else:
            warnings.append(
                "res/ 中有 %d 个目录不在 face_config.json 中，未处理（加 --prune 才会删除）：%s"
                % (len(stale), ", ".join(stale[:15]) + ("..." if len(stale) > 15 else ""))
            )

    # ---- mapping.json ----
    new_mapping = [{"emojiId": e["emojiId"], "describe": e["describe"], "emojiType": e["emojiType"]}
                   for e in entries]

    def dump(obj) -> bytes:
        text = json.dumps(obj, ensure_ascii=False, indent=2)
        return (text + "\n").replace("\n", "\r\n").encode("utf-8")

    new_bytes = dump(new_mapping)
    mapping_changed = True
    if os.path.exists(args.mapping):
        with open(args.mapping, "rb") as f:
            mapping_changed = f.read() != new_bytes
    if mapping_changed:
        applied.append("更新 mapping.json（%d -> %d 条）" % (len(old_mapping), len(new_mapping)))
        if not args.dry_run:
            with open(args.mapping, "wb") as f:
                f.write(new_bytes)
    else:
        stats["unchanged_files"] += 0

    # ---- 报告 ----
    log("", args.quiet)
    if not args.quiet and applied:
        log("--- 变更明细 ---")
        for line in applied[:200]:
            log("  " + line)
        if len(applied) > 200:
            log("  ... 其余 %d 项略" % (len(applied) - 200))
    if warnings:
        log("", args.quiet)
        log("--- 警告 (%d) ---" % len(warnings))
        for w in warnings:
            log("  ! " + w)

    log("", args.quiet)
    log("=== 汇总%s ===" % ("（dry-run，未写盘）" if args.dry_run else ""))
    log("  表情条目：新增 %d，修改 %d，未变 %d，合计 %d"
        % (stats["added_emojis"], stats["updated_emojis"],
           stats["unchanged_emojis"], len(new_mapping)))
    log("  文件操作：新增 %d，更新 %d，移除 %d，未变 %d"
        % (stats["added_files"], stats["updated_files"],
           stats["removed_files"], stats["unchanged_files"]))
    log("  mapping.json：%s" % ("已更新" if mapping_changed else "无变化"))
    if orphans:
        log("  提示：raw 中有 %d 个 static 资源无对应 face_config 条目（沿用仓库约定，未收录），"
            "id 形如 %s" % (len(orphans), ", ".join(str(x) for x in orphans[:8])))

    if args.strict and warnings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
