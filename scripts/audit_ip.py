#!/usr/bin/env python3
"""Multi-source IP & network purity auditor for TikTok operational diagnostics.

Queries:
1. ipinfo.io       (Geo, ASN/Org, Hostname PTR, Timezone)
2. api.ipapi.is    (Company/ASN type: isp vs hosting, datacenter/proxy/vpn/abuser flags)
3. rdap.arin.net   (Official RIR registration age / native allocation check)
4. Optional text parsers for browser-fetched Scamalytics & ping0.cc pages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import locale
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

KNOWN_SERVER_ASN_KEYWORDS = (
    "ntt ",
    "ntt america",
    "cogent",
    "hurricane electric",
    "choopa",
    "vultr",
    "digitalocean",
    "amazon",
    "aws",
    "google cloud",
    "microsoft",
    "oracle",
    "linode",
    "akamai",
    "cloudflare",
    "leaseweb",
    "zenlayer",
    "ovh",
    "hetzner",
    "contabo",
    "psychz",
    "multacom",
    "quadranet",
    "colocrossing",
    "sharktech",
    "dmit",
    "ceranetworks",
    "alibaba",
    "tencent",
    "ucloud",
    "datacamp",
    "m247",
)

KNOWN_RESIDENTIAL_ISP_KEYWORDS = (
    "at&t",
    "comcast",
    "charter",
    "spectrum",
    "verizon",
    "frontier",
    "cox communications",
    "centurylink",
    "lumen",
    "optimum",
    "altice",
    "t-mobile",
    "vodafone",
    "british telecom",
    "bt ",
    "virgin media",
    "sky uk",
    "deutsche telekom",
    "orange",
    "singtel",
    "starhub",
    "kddi",
    "softbank",
    "ntt docomo",
    "chunghwa",
    "hinet",
    "pccw",
)


def http_get_json(url: str, timeout: float = 8.0) -> dict[str, Any] | None:
    ctx = ssl.create_default_context()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except Exception as exc:
        return {"_error": str(exc), "_url": url}


def get_local_machine_fingerprint() -> dict[str, Any]:
    tz_name = time.tzname
    iana_tz = None
    if os.path.islink("/etc/localtime"):
        target = os.readlink("/etc/localtime")
        if "zoneinfo/" in target:
            iana_tz = target.split("zoneinfo/", 1)[1]
    if not iana_tz:
        try:
            out = subprocess.check_output(["date", "+%Z %z"], text=True, timeout=2).strip()
            iana_tz = out
        except Exception:
            iana_tz = str(tz_name)

    lang_env = os.environ.get("LANG") or os.environ.get("LC_ALL") or ""
    loc = locale.getdefaultlocale()
    return {
        "localIanaTimezone": iana_tz,
        "localUtcOffsetHours": round(-time.timezone / 3600.0, 2),
        "localLangEnv": lang_env,
        "localDefaultLocale": loc[0] if loc else None,
    }


def parse_arin_rdap(rdap: dict[str, Any] | None) -> dict[str, Any]:
    if not rdap or "_error" in rdap:
        return {"available": False, "error": (rdap or {}).get("_error")}
    events = rdap.get("events") or []
    reg_date = None
    changed_date = None
    for ev in events:
        if ev.get("eventAction") == "registration":
            reg_date = ev.get("eventDate")
        elif ev.get("eventAction") == "last changed":
            changed_date = ev.get("eventDate")

    cidrs = rdap.get("cidr0_cidrs") or []
    prefix_list = [f"{c.get('v4prefix')}/{c.get('length')}" for c in cidrs if c.get("v4prefix")]
    return {
        "available": True,
        "handle": rdap.get("handle"),
        "name": rdap.get("name"),
        "port43": rdap.get("port43"),
        "cidrs": prefix_list,
        "registrationDate": reg_date,
        "lastChangedDate": changed_date,
    }


def parse_scamalytics_text(text: str) -> dict[str, Any]:
    score_m = re.search(r"Fraud Score:\s*(\d+)", text, re.I)
    risk_m = re.search(r"Fraud Risk\s*\n+\s*([A-Za-z ]+?)\s*\n", text)

    def yn(label: str) -> str | None:
        m = re.search(rf"{re.escape(label)}\s*\n+\s*(Yes|No|Unknown)", text, re.I)
        return m.group(1) if m else None

    commercial_note = "commercial server" in text.lower()
    return {
        "fraudScore": int(score_m.group(1)) if score_m else None,
        "riskLevel": risk_m.group(1).strip() if risk_m else None,
        "isServer": yn("Server"),
        "isVpn": yn("Anonymizing VPN"),
        "isPublicProxy": yn("Public Proxy"),
        "isWebProxy": yn("Web Proxy"),
        "isResidentialProxy": yn("Residential Proxy"),
        "datacenter": yn("Datacenter"),
        "flaggedCommercialServerInProse": commercial_note,
    }


def parse_ping0_text(text: str) -> dict[str, Any]:
    ip_type = None
    if "IDC机房 IP" in text or "IDC机房IP" in text:
        ip_type = "IDC机房 IP"
    elif "家庭宽带 IP" in text or "家庭宽带IP" in text:
        ip_type = "家庭宽带 IP"

    risk_m = re.search(r"风控值[\s\S]{0,40}?(\d+%)", text)
    native = None
    if "原生 IP" in text:
        native = "广播 IP" if "广播 IP" in text else "原生 IP"
    shared_m = re.search(r"共享人数[\s\S]{0,50}?([0-9]+\s*-\s*[0-9]+[^\n]*|1000\+[^\n]*)", text)
    tt_m = re.search(r"TikTok\s*\n*([★☆ ]+)\s*\n*([^\n]*)", text)

    return {
        "ipType": ip_type,
        "riskPct": risk_m.group(1) if risk_m else None,
        "nativeStatus": native,
        "sharedUsers": shared_m.group(1).strip() if shared_m else None,
        "tiktokRating": f"{tt_m.group(1).strip()} {tt_m.group(2).strip()}".strip() if tt_m else None,
    }


def assess_connection_class(
    ipinfo: dict[str, Any] | None,
    ipapi: dict[str, Any] | None,
    scam: dict[str, Any] | None,
    ping0: dict[str, Any] | None,
) -> dict[str, Any]:
    org_str = " ".join(
        str(x or "")
        for x in [
            (ipinfo or {}).get("org"),
            (ipapi or {}).get("asn") if isinstance((ipapi or {}).get("asn"), str) else ((ipapi or {}).get("asn") or {}).get("org"),
            (ipapi or {}).get("company") if isinstance((ipapi or {}).get("company"), str) else ((ipapi or {}).get("company") or {}).get("name"),
        ]
    ).lower()

    hostname = (ipinfo or {}).get("hostname") or (ipapi or {}).get("hostname")
    asn_type = ((ipapi or {}).get("asn") or {}).get("type") if isinstance((ipapi or {}).get("asn"), dict) else None
    comp_type = ((ipapi or {}).get("company") or {}).get("type") if isinstance((ipapi or {}).get("company"), dict) else None

    reasons: list[str] = []
    if ping0 and ping0.get("ipType") == "IDC机房 IP":
        verdict = "IDC_SERVER_OR_FAKE_DUAL_ISP"
        reasons.append("ping0.cc classifies IP directly as 'IDC机房 IP'")
    elif scam and (scam.get("isServer") == "Yes" or scam.get("flaggedCommercialServerInProse")):
        verdict = "IDC_SERVER_OR_FAKE_DUAL_ISP"
        reasons.append("Scamalytics marks IP as commercial server (Server: Yes)")
    elif asn_type == "hosting" or comp_type == "hosting" or (ipapi or {}).get("is_datacenter") is True:
        verdict = "IDC_DATACENTER_HOSTING"
        reasons.append("ipapi.is classifies ASN/company as hosting/datacenter")
    elif any(k in org_str for k in KNOWN_SERVER_ASN_KEYWORDS):
        verdict = "IDC_SERVER_OR_FAKE_DUAL_ISP"
        reasons.append(f"Operator matches known commercial transit/hosting carrier ({org_str.strip()})")
    elif ping0 and ping0.get("ipType") == "家庭宽带 IP":
        verdict = "GENUINE_RESIDENTIAL_ISP"
        reasons.append("ping0.cc confirms '家庭宽带 IP'")
    elif any(k in org_str for k in KNOWN_RESIDENTIAL_ISP_KEYWORDS):
        verdict = "GENUINE_RESIDENTIAL_ISP"
        reasons.append(f"Operator matches consumer residential broadband ISP ({org_str.strip()})")
    elif asn_type == "isp" and comp_type == "isp":
        verdict = "PROBABLE_ISP_VERIFY_PING0"
        reasons.append("Dual ISP tag in ipapi.is; verify on ping0.cc/Scamalytics to rule out Tier-1 transit VPS")
    else:
        verdict = "UNCLASSIFIED_VERIFY_PING0"

    if not hostname:
        reasons.append("No PTR reverse-DNS hostname (common on commercial server blocks; residential ISPs usually set CPE rDNS)")

    return {
        "connectionClass": verdict,
        "hasReverseDnsHostname": bool(hostname),
        "hostname": hostname,
        "reasons": reasons,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Audit egress or target IP for TikTok operations.")
    ap.add_argument("--ip", help="Specific IPv4/IPv6 to audit (omit to audit current machine egress IP).")
    ap.add_argument("--scamalytics-file", help="Optional text dump of scamalytics.com/ip/<ip>.")
    ap.add_argument("--ping0-file", help="Optional text dump of ping0.cc/ip/<ip>.")
    ap.add_argument("--output", "-o", help="Optional file path to save JSON output.")
    args = ap.parse_args()

    is_local_egress = not bool(args.ip)
    ipinfo_url = f"https://ipinfo.io/{args.ip}/json" if args.ip else "https://ipinfo.io/json"
    ipinfo = http_get_json(ipinfo_url)
    target_ip = args.ip or (ipinfo or {}).get("ip")

    ipapi = http_get_json(f"https://api.ipapi.is/?q={target_ip}") if target_ip else None
    arin_raw = http_get_json(f"https://rdap.arin.net/registry/ip/{target_ip}") if target_ip else None
    arin = parse_arin_rdap(arin_raw)

    scam = None
    if args.scamalytics_file and os.path.exists(args.scamalytics_file):
        with open(args.scamalytics_file, "r", encoding="utf-8") as f:
            scam = parse_scamalytics_text(f.read())

    ping0 = None
    if args.ping0_file and os.path.exists(args.ping0_file):
        with open(args.ping0_file, "r", encoding="utf-8") as f:
            ping0 = parse_ping0_text(f.read())

    local_fp = get_local_machine_fingerprint() if is_local_egress else None
    ip_tz = (ipinfo or {}).get("timezone") or ((ipapi or {}).get("location") or {}).get("timezone") or (ipapi or {}).get("timezone")

    tz_mismatch = None
    if local_fp and ip_tz and local_fp.get("localIanaTimezone"):
        tz_mismatch = (ip_tz != local_fp["localIanaTimezone"])

    assessment = assess_connection_class(ipinfo, ipapi, scam, ping0)

    out = {
        "auditedAtUtc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "sourceScope": (
            "CURRENT_COMPUTER_EGRESS (NOTE: may differ from user's posting phone!)"
            if is_local_egress
            else "USER_SPECIFIED_TARGET_IP"
        ),
        "ip": target_ip,
        "geo": {
            "country": (ipinfo or {}).get("country") or (ipapi or {}).get("country"),
            "region": (ipinfo or {}).get("region") or (ipapi or {}).get("region"),
            "city": (ipinfo or {}).get("city") or (ipapi or {}).get("city"),
            "ipTimezone": ip_tz,
            "org": (ipinfo or {}).get("org") or (ipapi or {}).get("asn"),
        },
        "connectionAssessment": assessment,
        "arinRegistration": arin,
        "scamalytics": scam,
        "ping0": ping0,
        "localMachineFingerprint": local_fp,
        "localTimezoneMismatchWithIp": tz_mismatch,
        "rawIpapi": ipapi,
    }

    rendered = json.dumps(out, ensure_ascii=False, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(rendered + "\n")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
