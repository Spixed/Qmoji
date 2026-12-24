#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sync_android_qmoji.py — 把 raw/android-emoji/ 里的手机 QQ 表情资源整理进 res/ 和 mapping.json。

数据源
------
raw/android-emoji/sys_emoji_config.json     手机 QQ 9.3.95 下发的当前表情面板配置
raw/android-emoji/BaseEmojiSyastems/
    EmojiSystermResource/<id>/png/<id>.png        -> thumb.png
    EmojiSystermResource/<id>/apng/<id>.png       -> apng.png
    EmojiSystermResource/<id>/lottie/<id>.json    -> lottie.json
    EmojiSystermResource/<id>/lottie/**           -> lottie/**（变体，附加）
    EmojiSystermResource/<id>/interactive_res/**  -> interactive_res/**（互动表情附加素材）
    ThumbTemp/*.zip                               仅保留在 raw/，不进入 res/

规则
----
1. 原有 mapping.json 中已有的数字 emojiId（282 个）全部保留，emojiType 沿用旧值，
   旧 describe 不变；如果手机 raw 里有相同 id，则以手机 raw 覆盖 res 里的对应文件。
   手机里没有的旧 id（46 个）继续使用仓库里原先的 res 文件。
2. 手机 raw 新增的数字 emojiId（111 个）追加到 mapping.json：
   - describe 取 sys_emoji_config.json 的 describe；配置里没有的（538~544）留空字符串。
   - emojiType：有 lottie/<id>.json -> 2；否则 APNG 含 acTL 动画帧 -> 1；否则 0。
3. mapping.json 字段顺序、两空格缩进、CRLF、ensure_ascii=False 与旧格式一致，
   按数字 emojiId 升序。
4. 非数字的 68 个 Unicode emoji 目录、ThumbTemp 的 87 个 zip、id 清单 json
   保留在 raw/android-emoji 中，不进入数字 id 的 res/mapping（遵循既有仓库约定）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import sys
from collections import Counter
from pathlib import Path


def md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def png_has_animation(path: Path) -> bool:
    """APNG 含 acTL 块才算动画；普通 PNG 返回 False。"""
    with open(path, "rb") as f:
        if f.read(8) != b"\x89PNG\r\n\x1a\n":
            return False
        f.seek(8)
        while True:
            head = f.read(8)
            if len(head) < 8:
                return False
            length, ctype = struct.unpack(">I4s", head)
            if ctype == b"acTL":
                return True
            if ctype == b"IEND":
                return False
            f.seek(length + 4, os.SEEK_CUR)


def load_phone_config(raw: Path) -> dict:
    """返回 {emojiId(str): describe(str)}，含所有面板/分组中的条目。"""
    cfg_path = raw / "sys_emoji_config.json"
    if not cfg_path.exists():
        return {}
    cfg = read_json(cfg_path)
    out = {}
    for panel in cfg.values():
        if not isinstance(panel, dict):
            continue
        for group in panel.get("SysEmojiGroupList", []) or []:
            for entry in group.get("SysEmojiList", []) or []:
                eid = str(entry.get("emojiId", "")).strip()
                if eid and eid not in out:
                    out[eid] = entry.get("describe", "") or ""
    return out


def copy_if_changed(src: Path, dst: Path, stats: Counter, dry: bool, label: str = "") -> None:
    if not src.exists():
        return
    if dst.exists():
        if dst.is_file() and md5(src) == md5(dst):
            stats["unchanged_files"] += 1
            return
        action = "更新"
        stats["updated_files"] += 1
    else:
        action = "新增"
        stats["added_files"] += 1
    stats["changes"].append("%s %s" % (action, dst.as_posix()))
    if not dry:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def copy_tree_filtered(src_dir: Path, dst_dir: Path, stats: Counter, dry: bool) -> None:
    """复制 src_dir 下所有文件到 dst_dir，跳过 .DS_Store 等 macOS 杂项。"""
    if not src_dir.is_dir():
        return
    for root, _dirs, files in os.walk(src_dir):
        for fn in files:
            if fn in (".DS_Store", "Thumbs.db"):
                continue
            src = Path(root) / fn
            rel = src.relative_to(src_dir)
            copy_if_changed(src, dst_dir / rel, stats, dry)


def main() -> int:
    here = Path(__file__).resolve().parent
    repo = here.parent
    ap = argparse.ArgumentParser(description="把 raw/android-emoji 同步到 res/ 与 mapping.json")
    ap.add_argument("--raw", default=str(repo / "raw" / "android-emoji"))
    ap.add_argument("--res", default=str(repo / "res"))
    ap.add_argument("--mapping", default=str(repo / "mapping.json"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    raw = Path(args.raw)
    res = Path(args.res)
    mapping_path = Path(args.mapping)
    resource = raw / "BaseEmojiSyastems" / "EmojiSystermResource"

    if not resource.is_dir():
        print("错误：找不到 %s" % resource, file=sys.stderr)
        return 2
    if not mapping_path.exists():
        print("错误：找不到 %s" % mapping_path, file=sys.stderr)
        return 2

    old_mapping = read_json(mapping_path)
    old_by_id = {str(m["emojiId"]): m for m in old_mapping}
    descriptions = load_phone_config(raw)
    phone_ids = sorted((d.name for d in resource.iterdir() if d.is_dir() and d.name.isdigit()), key=int)
    phone_set = set(phone_ids)

    stats = Counter()
    changes: list[str] = []
    stats["changes"] = changes  # type: ignore[assignment]
    new_entries = []
    added_ids, updated_desc = [], []
    type_changes = []

    all_ids = sorted(set(old_by_id) | phone_set, key=int)
    for eid in all_ids:
        old = old_by_id.get(eid)
        pdir = resource / eid
        has_phone = eid in phone_set

        if old is not None:
            describe = old.get("describe", "")
            emoji_type = int(old.get("emojiType", 0))
            # 旧条目沿用原类型；记录手机素材下类型是否与旧类型一致（仅供报告）
            if has_phone:
                has_lottie = (pdir / "lottie" / f"{eid}.json").exists()
                animated = png_has_animation(pdir / "apng" / f"{eid}.png")
                inferred = 2 if has_lottie else (1 if animated else 0)
                if inferred != emoji_type:
                    type_changes.append((eid, emoji_type, inferred))
        else:
            describe = descriptions.get(eid, "")
            has_lottie = (pdir / "lottie" / f"{eid}.json").exists()
            animated = png_has_animation(pdir / "apng" / f"{eid}.png")
            emoji_type = 2 if has_lottie else (1 if animated else 0)
            added_ids.append(eid)
            if not describe:
                updated_desc.append(eid)

        new_entries.append({"emojiId": eid, "describe": describe, "emojiType": emoji_type})

        out_dir = res / eid
        # thumb.png
        phone_thumb = pdir / "png" / f"{eid}.png"
        old_thumb = out_dir / "thumb.png"
        copy_if_changed(phone_thumb if has_phone and phone_thumb.exists() else old_thumb,
                        old_thumb, stats, args.dry_run)
        # apng.png（只有 emojiType>=1 才有）
        if emoji_type >= 1:
            phone_apng = pdir / "apng" / f"{eid}.png"
            old_apng = out_dir / "apng.png"
            copy_if_changed(phone_apng if has_phone and phone_apng.exists() else old_apng,
                            old_apng, stats, args.dry_run)
        # lottie.json（只有 emojiType==2 才有）
        if emoji_type == 2:
            phone_lottie = pdir / "lottie" / f"{eid}.json"
            old_lottie = out_dir / "lottie.json"
            copy_if_changed(phone_lottie if has_phone and phone_lottie.exists() else old_lottie,
                            old_lottie, stats, args.dry_run)

        # 附加素材：多形态 lottie 变体（保留 id_*.json、surprise/ 等相对路径）
        phone_lottie_dir = pdir / "lottie"
        if phone_lottie_dir.is_dir():
            for root, _dirs, files in os.walk(phone_lottie_dir):
                for fn in files:
                    if fn in (".DS_Store", "Thumbs.db"):
                        continue
                    src = Path(root) / fn
                    rel = src.relative_to(phone_lottie_dir)
                    if rel.as_posix() == f"{eid}.json":
                        continue  # 已在顶层 lottie.json
                    copy_if_changed(src, out_dir / "lottie" / rel, stats, args.dry_run)
        # 附加素材：互动表情的交互帧资源
        phone_inter = pdir / "interactive_res"
        if phone_inter.is_dir():
            copy_tree_filtered(phone_inter, out_dir / "interactive_res", stats, args.dry_run)

    new_mapping = [{"emojiId": str(e["emojiId"]), "describe": e["describe"], "emojiType": int(e["emojiType"])}
                   for e in new_entries]

    def dump(obj) -> bytes:
        text = json.dumps(obj, ensure_ascii=False, indent=2)
        return (text + "\n").replace("\n", "\r\n").encode("utf-8")

    new_bytes = dump(new_mapping)
    mapping_changed = mapping_path.read_bytes() != new_bytes
    if mapping_changed and not args.dry_run:
        mapping_path.write_bytes(new_bytes)

    old_ids = set(old_by_id)
    old_only = sorted(old_ids - phone_set, key=int)
    common = sorted(old_ids & phone_set, key=int)

    print("=== 汇总%s ===" % ("（dry-run，未写盘）" if args.dry_run else ""))
    print("  旧 mapping：%d 条；手机 raw 数字 id：%d 个" % (len(old_mapping), len(phone_ids)))
    print("  旧有且手机有：%d；旧有但手机没有（保留旧 res）：%d" % (len(common), len(old_only)))
    print("  新增（手机有、旧 mapping 没有）：%d" % len(added_ids))
    print("  新 mapping 合计：%d 条" % len(new_mapping))
    print("  新类型分布：" + ", ".join("%s=%d" % (t, sum(1 for e in new_mapping if e["emojiType"] == t)) for t in (0, 1, 2)))
    print("  新增 id：%s" % ", ".join(added_ids))
    print("  新条目无 describe（配置中不存在）：%s" % ", ".join(updated_desc))
    print("  旧条目类型与手机素材推断不一致（旧值保留）：%s" % (type_changes or "无"))
    print("  文件：新增 %d，更新 %d，未变 %d" % (stats["added_files"], stats["updated_files"], stats["unchanged_files"]))
    print("  mapping.json：%s" % ("已更新" if mapping_changed and not args.dry_run else ("dry-run 将更新" if mapping_changed else "无变化")))
    if args.dry_run and changes:
        print("--- 前 60 项变更 ---")
        for line in changes[:60]:
            print("  " + line)
        if len(changes) > 60:
            print("  ... 其余 %d 项" % (len(changes) - 60))
    return 0


if __name__ == "__main__":
    sys.exit(main())
