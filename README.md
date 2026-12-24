# Qmoji

## Introduction

Collect QQ Emojis for personal use. (I called it Qmoji, so Qmoji is not the official name of this series of emojis)

This repo has two data sources, both archived in `raw/`:

1. **PC QQNT global base package** (`raw/emoji-resource/`, 2026-11-03 in this working copy): PC paths `/Users/{username}/Library/Containers/com.tencent.qq/Data/Library/Application Support/QQ/global/nt_data/Emoji/emoji-resource` (macOS) and `C:\Users\{username}\Documents\Tencent Files\nt_qq\global\nt_data\Emoji\emoji-resource` (Windows). It is only the frozen global base bundle; newer QQNT builds download incremental per-emoji packs into each account folder (`...\nt_qq\nt_data\Emoji\BaseEmojiSyastems\EmojiSystermResource\{emojiId}`).
2. **Android phone QQ 9.3.95 account cache** (`raw/android-emoji/`, exported 2026-12-24, phone QQ build 9.3.95 / versionCode 17260): the live source for the numbers listed below. It was pulled read-only from `/data/user/0/com.tencent.mobileqq/files/emoji` using `adb exec-out su -c "tar -cf - -C /data/user/0/com.tencent.mobileqq/files emoji"`, plus the read-only `sys_emoji_config.json` panel config from the same directory. The mobile cache is per-account; it does not contain every PC-only legacy emoji.

> This repo is not affiliated with Tencent. All rights reserved.

It includes Super Qmoji and Normal Qmoji, with various file formats like `lottie.json`, `apng.png` and `thumb.png`.

## Sources and current coverage

### 1. `raw/emoji-resource/` — PC QQNT global base (offline snapshot)

| Item | Count / Note |
|---|---|
| `face_config.json` | 282 `sysface` entries; `QHide=1` marks hidden entries |
| `sysface_res/static` | old static PNGs `s{id}.png`; 94 have no config entry and are not exported |
| `sysface_res/apng` | old APNGs `s{id}.png` |
| `qlottie/{pack}/{sticker}/{sticker}.json` | old Lottie animations |
| `emoji_res/`、`qsvg/` | old emoji_res (248 files) and qsvg directories; this is the source documented in earlier revisions and in `.workbuddy/memory/2026-09-15.md` |

This snapshot stopped updating on 2026-11-03 and is missing later emoji IDs. Newer PC QQNT data is cached per logged-in account under `C:\Users\{username}\Documents\Tencent Files\{qq}\nt_qq\nt_data\Emoji\`; see the source list above.

### 2. `raw/android-emoji/` — Android QQ 9.3.95 live cache (current export)

From `/data/user/0/com.tencent.mobileqq/files/emoji/`:

| Path under `raw/android-emoji/` | Contents | Count |
|---|---|---|
| `sys_emoji_config.json` | live panel config (normalPanelResult, otherPanelResult, redHeartPanelResult, superPanelResult); includes per-entry `downloadInfo.{base,advanced}ResDownloadUrl` on `wa.qq.com` | 290,602 bytes, SHA-256 `b7327c8d2164797089f71562f9d8e5dd2289834bc2ee3281567801552e3cc3cf` |
| `BaseEmojiSyastems/EmojiSystermResource/` | one directory per cached emoji: `png/{id}.png` (static thumbnail), `apng/{id}.png` (APNG), optional `lottie/{id}.json` plus extra variants `{id}_N.json` / `surprise/`, optional `interactive_res/` for interactive emojis | 418 entries = 347 numeric dirs + 68 Unicode dirs + 3 id-list JSON files; 1,768 files, 206,246,560 bytes |
| `BaseEmojiSyastems/ThumbTemp/` | original downloaded ZIP packs `{id}_{base,advance}.zip` and `Pull*` packs; kept raw, not exported to `res/` | 87 files, 114,807,107 bytes |

Config totals: 465 panel entries across 4 panels; de-duplicated by emojiId → 408 unique IDs (340 numeric + 68 Unicode). Numeric IDs 0..544. The 68 Unicode emojis are the `EMOJI_EMOJI` group (`😊` etc., stored as `EmojiSystermResource/<char>/png/<char>.png`).

Phone local vs config:

- All 340 numeric config IDs are present in the phone's `EmojiSystermResource/`.
- 7 extra numeric IDs (`538`–`544`) are cached locally at 2026-12-23 11:57 with `apng` + `png`, but are not listed in the current `sys_emoji_config.json`; they have empty `describe` in `mapping.json` and are kept (type 1).
- Included hidden entries (`isHide=true`, 47 panel rows / unique IDs) remain in the export because their files are present locally.

PC vs phone: PC active account `2199098521` had only 312 numeric dirs up to `532`; the phone export has 347 numeric dirs up to `544`. 46 old PC/mapping IDs (`55, 122, 180, 193, ...`) are no longer in the phone cache and are preserved from the old PC source in `res/`.

### Exported layout (`raw/android-emoji.tar`)

The full phone `files/emoji` tree was archived as `raw/android-emoji.tar` (323,685,376 bytes) and unpacked into `raw/android-emoji/`. On Windows with `C:\Windows\system32\tar.exe`, UTF-8 names like `☀`, `😊` were mis-decoded as GBK mojibake when extracting; the extraction was redone with Python `tarfile` (UTF-8) and the 68 Unicode dirs are correct. `raw/` is gitignored (`.gitignore`: `raw/*`), so these raw files are local archives, not tracked diffs.

## How `mapping.json` and `res/` are derived from the Android source

`scripts/sync_android_qmoji.py` is the current sync script (the older `scripts/sync_qmoji.py` documents the legacy PC `face_config.json` → `sysface_res`/`qlottie` mapping):

- For each **numeric** `emojiId` directory under `BaseEmojiSyastems/EmojiSystermResource/<id>/`:
  - `res/<id>/thumb.png` ← `png/<id>.png`
  - `res/<id>/apng.png` ← `apng/<id>.png` when `emojiType >= 1`
  - `res/<id>/lottie.json` ← `lottie/<id>.json` when `emojiType == 2`
  - `res/<id>/lottie/**` ← extra `{id}_1.json`… variants and `surprise/` files (78 files across 11 dirs: `114, 358, 359, 394, 417, 421, 431, 487, 502, 514, 534`)
  - `res/<id>/interactive_res/**` ← `interactive_res/**` for interactive emojis `443`–`448` (538 files, 3.2 MB)
- `emojiType` for **new** entries: `2` if `lottie/<id>.json` exists; else `1` if `apng/<id>.png` has an `acTL` APNG animation chunk; else `0`. For the **old** 282 entries the existing `emojiType` is kept as-is (13 old type-1 entries `37, 46, 56, 89, 112, 144, 147, 169, 273, 306, 334, 336, 347` have a phone `apng` without an `acTL` animation chunk; `144` and `147` are byte-identical to `thumb.png`, the rest are static alternate frames differing from `thumb.png`. Old `emojiType` values are preserved for compatibility).
- `describe` comes from `sys_emoji_config.json` `SysEmojiGroupList[].SysEmojiList[].describe` for new config-listed IDs; old 282 entries keep old `describe`; `538`–`544` get `""`.
- Old-only IDs (46 not present on phone) keep their existing `res/<id>/*` files untouched; old IDs present on phone have their `res/` files overwritten from phone raw when bytes differ (7 modified: `332` thumb+apng, `344` apng, `358` apng, `359` apng, `365` thumb, `367` thumb).
- Non-numeric 68 Unicode dirs and `ThumbTemp` zips stay in `raw/android-emoji/` (not written to `res/`, following the repo's numeric-id convention).

Sync command (writes only inside this repo):

```powershell
python -X utf8 scripts\sync_android_qmoji.py --dry-run   # preview
python -X utf8 scripts\sync_android_qmoji.py            # apply
```

Current result after sync: `mapping.json` 282 → **393** entries; `res/` 282 → **393** numeric directories (1,545 files, 192.1 MB); type distribution `0=39, 1=172, 2=182`; 111 new IDs (all phone numeric IDs 419–544 not previously in mapping, including `443`–`448` interactive and `538`–`544`). Phone `538`–`544` have no config `describe` (empty string).

## Usage

1. Fetch `mapping.json` from this repo. You can use `https://raw.githubusercontent.com/Spixed/Qmoji/refs/heads/main/mapping.json` or `https://cdn.jsdelivr.net/gh/Spixed/Qmoji@main/mapping.json` to fetch it.
2. Use `mapping.json` to check the emojiId you want to use. (to see the structure of this json in detail, read the document below)
3. Fetch the emoji files from this repo. Use `https://raw.githubusercontent.com/Spixed/Qmoji/refs/heads/main/res/{emojiId}/{thumb.png[|apng.png|(lottie.json)]}` or `https://cdn.jsdelivr.net/gh/Spixed/Qmoji@main/res/{emojiId}/{thumb.png[|apng.png|(lottie.json)]}` to fetch it.

> Of course you can fork it and change the url to your own repo. 
> Or also you can clone it to your local machine to use it locally. 

### Structure of `mapping.json`

`mapping.json` is a json file that maps the emojiId to the emoji files. The structure of this json is as follows:

```json
[
    ...
    {
        "emojiId": "(str, crucial to find resources of this emoji; numeric string in the current file)",
        "describe": "/(str, emoji describe, used to describe the meaning of this emoji, while for most qmojis, we don't use it in the meanings given by QQ official; empty string for ids absent from the current phone config)",
        "emojiType": "(int, 0 for normal qmoji which only has thumb.png, 1 for normal qmoji which has apng.png and thumb.png, and 2 for super qmoji which has lottie.json, apng.png and thumb.png)"
    },
    ...
]
```

Additional files (optional, present for some ids): `res/<id>/lottie/*.json` multi-form lottie variants; `res/<id>/interactive_res/**` interactive emoji frames. Both are extras beyond the primary `thumb.png` / `apng.png` / `lottie.json` contract.
