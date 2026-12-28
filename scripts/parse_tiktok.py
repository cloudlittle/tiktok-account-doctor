#!/usr/bin/env python3
"""Deterministic parser for TikTok profile and video SSR rehydration payloads.

Accepts a JSON file (or stdin) collected via zero-cookie browser fetch.
Supported input shapes:
1. Recommended bundle produced by the SKILL.md browser snippet:
   {
     "handle": "example_handle",
     "profileHtml": "<!DOCTYPE html>...",   # or "profileRehydration": {...}
     "videos": [
       {"url": "...", "html": "..."},       # or {"vd": {...}} / full rehydration
       ...
     ]
   }
2. Legacy / raw rehydration dict or list of video-detail dicts.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import defaultdict
from typing import Any

REHYDRATION_RE = re.compile(
    r'<script[^>]*id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>([\s\S]*?)</script>'
)
ENV_RE = re.compile(
    r'<script[^>]*id="tiktok-environment"[^>]*>([\s\S]*?)</script>'
)
HASHTAG_RE = re.compile(r"#([\w\u0080-\uffff]+)")

BORDERLINE_TAGS = {
    "feet",
    "foot",
    "solesfantasy",
    "soles",
    "footfetish",
    "feetfetish",
    "toes",
    "barefoot",
    "stockingsfetish",
    "nsfw",
    "18plus",
    "onlyfans",
    "spicy",
}

TYPO_TAGS = {
    "flp": "fyp",
    "fpy": "fyp",
    "forupage": "foryoupage",
}


def fmt_ts_utc_and_bj(ts: int | str | None) -> dict[str, Any]:
    try:
        val = int(ts or 0)
    except (ValueError, TypeError):
        val = 0
    if val <= 0:
        return {"unix": 0, "utc": None, "utc8": None}
    d_utc = dt.datetime.fromtimestamp(val, dt.timezone.utc)
    d_bj = dt.datetime.fromtimestamp(val, dt.timezone(dt.timedelta(hours=8)))
    return {
        "unix": val,
        "utc": d_utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "utc8": d_bj.strftime("%Y-%m-%d %H:%M:%S +08:00"),
    }


def classify_tos_url(url: str | None) -> dict[str, str]:
    if not url:
        return {"cluster": "UNKNOWN", "bucket": "", "host": ""}
    host_m = re.match(r"^https?://([^/]+)", url)
    host = host_m.group(1) if host_m else ""
    bucket = ""
    if "/tos/" in url:
        parts = url.split("/tos/", 1)[1].split("/")
        bucket = "/".join(parts[:2])
    elif ".com/" in url:
        bucket = url.split(".com/", 1)[1].split("/", 1)[0]

    low = f"{host}/{bucket}".lower()
    if any(k in low for k in ("useast5", "useast8", "-tx", "tiktokcdn-us.com", ".us.tiktok.com")):
        cluster = "US_NATIVE_ORACLE (US-TTP2)"
    elif any(k in low for k in ("euttp", "useast2a", "no1a", "tos-ie", "tiktokcdn-eu")):
        cluster = "EU_NATIVE_CLOVER (EU-TTP)"
    elif any(k in low for k in ("alisg", "-sg")):
        cluster = "APAC_SINGAPORE (ALISG)"
    elif "maliva" in low:
        cluster = "ROW_VIRGINIA_LEGACY (MALIVA)"
    else:
        cluster = "OTHER"
    return {"cluster": cluster, "bucket": bucket, "host": host}


def expected_cluster_for_country(country: str | None) -> list[str]:
    if not country:
        return []
    c = country.upper()
    if c == "US":
        return ["US_NATIVE_ORACLE (US-TTP2)"]
    if c in {
        "GB", "DE", "FR", "IT", "ES", "NL", "SE", "NO", "PL", "IE", "BE",
        "AT", "CH", "PT", "DK", "FI", "GR", "CZ", "RO", "HU",
    }:
        return ["EU_NATIVE_CLOVER (EU-TTP)", "ROW_VIRGINIA_LEGACY (MALIVA)"]
    if c in {
        "SG", "MY", "TH", "VN", "ID", "PH", "JP", "KR", "HK", "TW", "MO",
        "AU", "NZ",
    }:
        return ["APAC_SINGAPORE (ALISG)"]
    return ["ROW_VIRGINIA_LEGACY (MALIVA)", "APAC_SINGAPORE (ALISG)", "US_NATIVE_ORACLE (US-TTP2)"]


def extract_from_html(html: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    rehyd = None
    env = None
    m = REHYDRATION_RE.search(html)
    if m:
        try:
            rehyd = json.loads(m.group(1))
        except json.JSONDecodeError:
            rehyd = None
    em = ENV_RE.search(html)
    if em:
        try:
            env = json.loads(em.group(1))
        except json.JSONDecodeError:
            env = None
    return rehyd, env


def parse_profile_scope(scope: dict[str, Any], env: dict[str, Any] | None) -> dict[str, Any]:
    app_ctx = scope.get("webapp.app-context") or {}
    logged_user = app_ctx.get("user")
    observer_warning = None
    if isinstance(logged_user, dict) and logged_user.get("uid"):
        observer_warning = {
            "contaminated": True,
            "observer_uid": logged_user.get("uid"),
            "observer_uniqueId": logged_user.get("uniqueId"),
            "observer_storeRegion": logged_user.get("storeRegion"),
            "observer_ageGateRegion": logged_user.get("ageGateRegion"),
            "message": (
                "WARNING: Fetch carried an authenticated observer session cookie! "
                "Storage CDN URLs (e.g. tos-alisg) may reflect the observer account rather than the target account. "
                "Re-fetch with fetch(url, { credentials: 'omit' })."
            ),
        }

    ud = scope.get("webapp.user-detail") or {}
    uinfo = ud.get("userInfo") or {}
    user = uinfo.get("user") or {}
    stats = uinfo.get("statsV2") or uinfo.get("stats") or {}

    uid_str = str(user.get("id") or "0")
    uid_int = int(uid_str) if uid_str.isdigit() else 0
    snow_ts = (uid_int >> 32) if uid_int > 0 else 0
    create_ts = int(user.get("createTime") or 0)
    gap_days = round((create_ts - snow_ts) / 86400.0, 2) if (snow_ts > 0 and create_ts > 0) else 0.0

    avatar_cls = classify_tos_url(user.get("avatarLarger"))
    video_count = int(stats.get("videoCount") or 0)

    return {
        "statusCode": ud.get("statusCode"),
        "statusMsg": ud.get("statusMsg", ""),
        "observerSessionWarning": observer_warning,
        "tiktokEnvironment": {
            "region": (env or {}).get("region"),
            "vregion": ((env or {}).get("regionInfo") or {}).get("vregion") or (env or {}).get("vregion"),
            "vgeo": ((env or {}).get("regionInfo") or {}).get("vgeo"),
            "idc": (env or {}).get("idc"),
            "appContextRegion": app_ctx.get("region"),
        },
        "account": {
            "id": uid_str,
            "uniqueId": user.get("uniqueId"),
            "nickname": user.get("nickname"),
            "signature": user.get("signature"),
            "language": user.get("language"),
            "verified": user.get("verified"),
            "privateAccount": user.get("privateAccount"),
            "secret": user.get("secret"),
            "ftc": user.get("ftc"),
            "ttSeller": user.get("ttSeller"),
            "commerceUser": (user.get("commerceUserInfo") or {}).get("commerceUser"),
            "isEmbedBanned": user.get("isEmbedBanned"),
            "commentSetting": user.get("commentSetting"),
            "duetSetting": user.get("duetSetting"),
            "stitchSetting": user.get("stitchSetting"),
            "downloadSetting": user.get("downloadSetting"),
            "snowflakeIdTimestamp": fmt_ts_utc_and_bj(snow_ts),
            "createTime": fmt_ts_utc_and_bj(create_ts),
            "idToCreateTimeGapDays": gap_days,
            "hasPreGeneratedDeviceIdGap": abs(gap_days) >= 7.0,
            "nickNameModifyTime": fmt_ts_utc_and_bj(user.get("nickNameModifyTime")),
            "uniqueIdModifyTime": fmt_ts_utc_and_bj(user.get("uniqueIdModifyTime")),
            "avatarStorage": avatar_cls,
        },
        "stats": {
            "followerCount": int(stats.get("followerCount") or 0),
            "followingCount": int(stats.get("followingCount") or 0),
            "heartCount": int(stats.get("heartCount") or stats.get("heart") or 0),
            "videoCount": video_count,
            "friendCount": int(stats.get("friendCount") or 0),
        },
        "zeroPublicVideosAlert": video_count == 0,
    }


def parse_video_item(item: dict[str, Any], env: dict[str, Any] | None = None, now_ts: int | None = None) -> dict[str, Any]:
    now_ts = now_ts or int(dt.datetime.now(dt.timezone.utc).timestamp())
    vid = item.get("video") or {}
    stats = item.get("statsV2") or item.get("stats") or {}
    music = item.get("music") or {}

    create_ts = int(item.get("createTime") or 0)
    age_hours = round(max(0, now_ts - create_ts) / 3600.0, 2) if create_ts > 0 else None

    plays = int(stats.get("playCount") or 0)
    likes = int(stats.get("diggCount") or 0)
    comments = int(stats.get("commentCount") or 0)
    shares = int(stats.get("shareCount") or 0)
    collects = int(stats.get("collectCount") or 0)
    like_rate = round((likes / plays) * 100.0, 2) if plays > 0 else 0.0

    width = int(vid.get("width") or 0)
    height = int(vid.get("height") or 0)
    short_edge = min(width, height) if (width and height) else 0
    bitrate_bps = int(vid.get("bitrate") or 0)

    vq_raw = vid.get("VQScore")
    try:
        vq_score = float(vq_raw) if vq_raw not in (None, "") else None
    except (ValueError, TypeError):
        vq_score = None

    play_cls = classify_tos_url(vid.get("playAddr"))
    uri = ((vid.get("PlayAddrStruct") or {}).get("Uri")) or ""

    is_aigc = bool(item.get("IsAigc"))
    show_aigc = bool(item.get("ShowAIGC"))
    creator_declared_aigc = is_aigc or show_aigc
    aigc_type = str(item.get("aigcLabelType") or "")
    mod_aigc_type = str(item.get("moderationAigcLabelType") or "")
    undisclosed_aigc = (not creator_declared_aigc) and (aigc_type in {"1", "2"} or mod_aigc_type in {"1", "2"})

    challenges = [c.get("title", "") for c in (item.get("challenges") or []) if c.get("title")]
    desc = item.get("desc") or ""
    if not challenges and desc:
        challenges = HASHTAG_RE.findall(desc)

    low_tags = [t.lower() for t in challenges]
    borderline_hits = sorted({t for t in low_tags if t in BORDERLINE_TAGS})
    typo_hits = {t: TYPO_TAGS[t] for t in low_tags if t in TYPO_TAGS}

    return {
        "id": str(item.get("id") or ""),
        "createTime": fmt_ts_utc_and_bj(create_ts),
        "ageHours": age_hours,
        "locationCreated": item.get("locationCreated"),
        "textLanguage": item.get("textLanguage"),
        "plays": plays,
        "likes": likes,
        "comments": comments,
        "shares": shares,
        "collects": collects,
        "likeToPlayPct": like_rate,
        "videoSpec": {
            "resolution": f"{width}x{height}",
            "is1080pOrAbove": short_edge >= 1080,
            "isPortrait": height >= width,
            "durationSec": int(vid.get("duration") or 0),
            "bitrateKbps": round(bitrate_bps / 1000.0, 1) if bitrate_bps else 0,
            "codecType": vid.get("codecType"),
            "VQScore": vq_score,
            "vqAssessment": (
                "pending_queue" if (vq_score == 0 and (age_hours or 0) < 4)
                else "high (>=75)" if (vq_score and vq_score >= 75)
                else "medium (65-74.9)" if (vq_score and vq_score >= 65)
                else "low (<65)" if vq_score is not None
                else "unknown"
            ),
            "videoStorage": play_cls,
            "uriPrefix": uri[:9],
        },
        "environment": {
            "vregion": ((env or {}).get("regionInfo") or {}).get("vregion"),
            "vgeo": ((env or {}).get("regionInfo") or {}).get("vgeo"),
        } if env else None,
        "aigc": {
            "creatorDeclaredIsAigc": is_aigc,
            "showAIGC": show_aigc,
            "creatorDeclaredAny": creator_declared_aigc,
            "aigcLabelType": aigc_type or None,
            "moderationAigcLabelType": mod_aigc_type or None,
            "undisclosedAigcRisk": undisclosed_aigc,
        },
        "commercialAndModeration": {
            "isAd": bool(item.get("isAd")),
            "adAuthorization": bool(item.get("adAuthorization")),
            "isReviewing": bool(item.get("isReviewing")),
            "takeDown": item.get("takeDown"),
            "secret": bool(item.get("secret")),
            "itemCommentStatus": item.get("itemCommentStatus"),
            "warnInfo": item.get("warnInfo") or [],
            "itemControl": item.get("item_control") or {},
        },
        "classification": {
            "CategoryType": item.get("CategoryType"),
            "diversificationId": item.get("diversificationId"),
            "diversificationLabels": item.get("diversificationLabels"),
        },
        "music": {
            "id": str(music.get("id") or ""),
            "title": music.get("title"),
            "isOriginalSound": bool(music.get("original")),
            "isCommerceMusic": bool(music.get("is_commerce_music")),
        },
        "hashtags": challenges,
        "borderlineHashtagsHit": borderline_hits,
        "typoHashtagsHit": typo_hits,
        "descPreview": desc[:100],
    }


def summarize_videos_and_alignment(
    profile_summary: dict[str, Any] | None,
    parsed_videos: list[dict[str, Any]],
) -> dict[str, Any]:
    loc_counts: dict[str, int] = defaultdict(int)
    cluster_counts: dict[str, int] = defaultdict(int)
    div_groups: dict[str, dict[str, Any]] = {}

    undisclosed_aigc_count = 0
    ad_auth_count = 0
    below_1080p_count = 0
    all_borderline: set[str] = set()
    all_typos: dict[str, str] = {}
    vq_values: list[float] = []

    for v in parsed_videos:
        if v.get("locationCreated"):
            loc_counts[str(v["locationCreated"]).upper()] += 1
        c_name = v["videoSpec"]["videoStorage"]["cluster"]
        if c_name != "UNKNOWN":
            cluster_counts[c_name] += 1
        if v["aigc"]["undisclosedAigcRisk"]:
            undisclosed_aigc_count += 1
        if v["commercialAndModeration"]["adAuthorization"]:
            ad_auth_count += 1
        if not v["videoSpec"]["is1080pOrAbove"]:
            below_1080p_count += 1
        vq = v["videoSpec"]["VQScore"]
        if vq and vq > 0:
            vq_values.append(vq)
        all_borderline.update(v["borderlineHashtagsHit"])
        all_typos.update(v["typoHashtagsHit"])

        div_id = str(v["classification"].get("diversificationId") or "unclassified")
        labels = v["classification"].get("diversificationLabels") or []
        if div_id not in div_groups:
            div_groups[div_id] = {
                "diversificationId": div_id,
                "labels": labels,
                "CategoryType": v["classification"].get("CategoryType"),
                "videoCount": 0,
                "totalPlays": 0,
                "maxPlays": 0,
                "totalLikes": 0,
                "totalShares": 0,
                "totalCollects": 0,
            }
        g = div_groups[div_id]
        g["videoCount"] += 1
        g["totalPlays"] += v["plays"]
        g["maxPlays"] = max(g["maxPlays"], v["plays"])
        g["totalLikes"] += v["likes"]
        g["totalShares"] += v["shares"]
        g["totalCollects"] += v["collects"]

    for g in div_groups.values():
        cnt = g["videoCount"]
        tp = g["totalPlays"]
        g["avgPlays"] = round(tp / cnt, 1) if cnt else 0
        g["overallLikeToPlayPct"] = round((g["totalLikes"] / tp) * 100.0, 2) if tp > 0 else 0.0

    inferred_country = max(loc_counts, key=loc_counts.get) if loc_counts else None
    dominant_cluster = max(cluster_counts, key=cluster_counts.get) if cluster_counts else None
    if not dominant_cluster and profile_summary:
        dominant_cluster = profile_summary["account"]["avatarStorage"]["cluster"]

    expected = expected_cluster_for_country(inferred_country)
    if not inferred_country:
        alignment_status = "NEEDS_TARGET_COUNTRY (0 videos or no locationCreated)"
    elif dominant_cluster in expected:
        alignment_status = "ALIGNED"
    else:
        alignment_status = f"MISMATCH (target={inferred_country}, actual_cluster={dominant_cluster}, expected={expected})"

    observer_contaminated = bool(
        profile_summary and profile_summary.get("observerSessionWarning")
    )
    if observer_contaminated:
        alignment_status = "INVALIDATED_BY_OBSERVER_COOKIE (" + alignment_status + ")"

    sorted_pools = sorted(
        div_groups.values(),
        key=lambda x: (x["overallLikeToPlayPct"], x["avgPlays"]),
        reverse=True,
    )

    return {
        "sampledVideoCount": len(parsed_videos),
        "inferredTargetCountry": inferred_country,
        "locationCreatedDistribution": dict(loc_counts),
        "dominantStorageCluster": dominant_cluster,
        "storageClusterDistribution": dict(cluster_counts),
        "clusterAlignmentStatus": alignment_status,
        "avgVQScore": round(sum(vq_values) / len(vq_values), 2) if vq_values else None,
        "below1080pCount": below_1080p_count,
        "undisclosedAigcVideoCount": undisclosed_aigc_count,
        "adAuthorizationEnabledCount": ad_auth_count,
        "borderlineHashtagsFound": sorted(all_borderline),
        "typoHashtagsFound": all_typos,
        "uniqueDiversificationPoolCount": len([k for k in div_groups if k != "unclassified"]),
        "nicheJumpingRisk": len([k for k in div_groups if k != "unclassified"]) >= 3,
        "diversificationPoolsRanked": sorted_pools,
    }


def load_and_parse(payload: Any) -> dict[str, Any]:
    profile_summary = None
    parsed_videos: list[dict[str, Any]] = []

    if isinstance(payload, dict):
        # Case A: profileHtml or profileRehydration or direct rehydration
        p_rehyd = payload.get("profileRehydration")
        p_env = payload.get("profileEnv") or payload.get("tiktokEnv")
        if payload.get("profileHtml"):
            r, e = extract_from_html(payload["profileHtml"])
            p_rehyd = p_rehyd or r
            p_env = p_env or e
        elif "__DEFAULT_SCOPE__" in payload:
            p_rehyd = payload
        elif isinstance(payload.get("rehydration"), dict):
            p_rehyd = payload["rehydration"]

        if isinstance(p_rehyd, dict) and "__DEFAULT_SCOPE__" in p_rehyd:
            scope = p_rehyd["__DEFAULT_SCOPE__"]
            if "webapp.user-detail" in scope:
                profile_summary = parse_profile_scope(scope, p_env)
            if "webapp.video-detail" in scope:
                item = (scope["webapp.video-detail"].get("itemInfo") or {}).get("itemStruct")
                if item:
                    parsed_videos.append(parse_video_item(item, p_env))

        for v_entry in payload.get("videos") or []:
            if not isinstance(v_entry, dict):
                continue
            v_rehyd = v_entry.get("rehydration")
            v_env = v_entry.get("env")
            if v_entry.get("html"):
                r, e = extract_from_html(v_entry["html"])
                v_rehyd = v_rehyd or r
                v_env = v_env or e
            vd = v_entry.get("vd")
            if not vd and isinstance(v_rehyd, dict):
                vd = (v_rehyd.get("__DEFAULT_SCOPE__") or {}).get("webapp.video-detail")
            if isinstance(vd, dict):
                item = (vd.get("itemInfo") or {}).get("itemStruct")
                if item:
                    parsed_videos.append(parse_video_item(item, v_env))

    elif isinstance(payload, list):
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            if entry.get("html"):
                r, e = extract_from_html(entry["html"])
                scope = (r or {}).get("__DEFAULT_SCOPE__") or {}
                if "webapp.user-detail" in scope and not profile_summary:
                    profile_summary = parse_profile_scope(scope, e)
                if "webapp.video-detail" in scope:
                    item = (scope["webapp.video-detail"].get("itemInfo") or {}).get("itemStruct")
                    if item:
                        parsed_videos.append(parse_video_item(item, e))
            else:
                if entry.get("ud") and not profile_summary:
                    profile_summary = parse_profile_scope({"webapp.user-detail": entry["ud"]}, None)
                if entry.get("vd"):
                    item = (entry["vd"].get("itemInfo") or {}).get("itemStruct")
                    if item:
                        parsed_videos.append(parse_video_item(item, None))

    # Deduplicate videos by id while preserving order (newest first)
    seen: set[str] = set()
    unique_videos: list[dict[str, Any]] = []
    for v in sorted(parsed_videos, key=lambda x: x["createTime"]["unix"], reverse=True):
        vid_id = v["id"]
        if vid_id and vid_id in seen:
            continue
        if vid_id:
            seen.add(vid_id)
        unique_videos.append(v)

    agg = summarize_videos_and_alignment(profile_summary, unique_videos)
    return {
        "profile": profile_summary,
        "aggregateDiagnosis": agg,
        "videos": unique_videos,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Parse TikTok profile & video rehydration data.")
    ap.add_argument("--input", "-i", help="Path to JSON file (omit to read stdin).")
    ap.add_argument("--profile-json", help="Optional separate profile JSON file to merge.")
    ap.add_argument("--output", "-o", help="Optional path to write parsed JSON output.")
    args = ap.parse_args()

    if args.input:
        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = json.load(sys.stdin)

    result = load_and_parse(data)

    if args.profile_json:
        with open(args.profile_json, "r", encoding="utf-8") as f:
            p_data = json.load(f)
        p_res = load_and_parse(p_data)
        if p_res.get("profile"):
            result["profile"] = p_res["profile"]
            result["aggregateDiagnosis"] = summarize_videos_and_alignment(
                result["profile"], result["videos"]
            )

    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(rendered + "\n")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
