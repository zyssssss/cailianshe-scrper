#!/usr/bin/env python3
"""抓取财联社电报（https://www.cls.cn/telegraph）的轻量脚本。

特性：
1. 优先尝试 CLS 的 JSON 接口（候选端点可配置）
2. 接口不可用时，回退到页面 HTML 解析
3. 支持按条数、关键词和起始时间过滤
4. 可输出为 json / jsonl / text

说明：CLS 站点可能会随时调整接口字段、鉴权或反爬策略；
如果线上环境触发 403/风控，请配合代理、Cookie 或 UA 头使用。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Iterable


DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
)


@dataclass
class TelegraphItem:
    id: str
    title: str
    content: str
    ctime: str
    level: str | None = None
    source: str | None = None


def _request_text(url: str, timeout: int = 20, ua: str = DEFAULT_UA, cookie: str | None = None) -> str:
    req = urllib.request.Request(url)
    req.add_header("User-Agent", ua)
    req.add_header("Accept", "application/json,text/html;q=0.9,*/*;q=0.8")
    if cookie:
        req.add_header("Cookie", cookie)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _safe_json_load(text: str) -> Any | None:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _extract_from_json_payload(payload: Any) -> list[TelegraphItem]:
    """兼容常见字段结构，尽量提取电报列表。"""
    if payload is None:
        return []

    candidates: list[dict[str, Any]] = []

    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            candidates = payload["data"]
        elif isinstance(payload.get("data"), dict):
            data = payload["data"]
            for k in ("items", "list", "roll_data", "telegraph"):
                if isinstance(data.get(k), list):
                    candidates = data[k]
                    break
        elif isinstance(payload.get("list"), list):
            candidates = payload["list"]

    out: list[TelegraphItem] = []
    for x in candidates:
        if not isinstance(x, dict):
            continue
        item = TelegraphItem(
            id=str(x.get("id") or x.get("news_id") or x.get("item_id") or ""),
            title=str(x.get("title") or "").strip(),
            content=str(x.get("content") or x.get("brief") or "").strip(),
            ctime=str(x.get("ctime") or x.get("time") or x.get("created_at") or "").strip(),
            level=(str(x.get("level")).strip() if x.get("level") is not None else None),
            source=(str(x.get("source") or x.get("source_name")).strip() if (x.get("source") or x.get("source_name")) else None),
        )
        if item.id or item.title or item.content:
            out.append(item)

    return out


def _extract_from_html(html: str) -> list[TelegraphItem]:
    """简单 HTML 回退解析，不保证长期稳定。"""
    out: list[TelegraphItem] = []

    # 尝试解析前端内联 JSON（常见：window.__INITIAL_STATE__ = {...};）
    m = re.search(r"__INITIAL_STATE__\s*=\s*(\{.*?\})\s*;", html, flags=re.S)
    if m:
        payload = _safe_json_load(m.group(1))
        items = _extract_from_json_payload(payload)
        if items:
            return items

    # 回退：抓取 telegraph-item 结构（结构变动时可能失效）
    blocks = re.findall(r"<div[^>]*class=\"[^\"]*telegraph-item[^\"]*\"[^>]*>(.*?)</div>\s*</div>", html, flags=re.S)
    for idx, b in enumerate(blocks, start=1):
        text = re.sub(r"<[^>]+>", "", b)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        out.append(TelegraphItem(id=f"html-{idx}", title="", content=text, ctime=""))

    return out


def fetch_telegraph(
    limit: int,
    keyword: str | None = None,
    since: str | None = None,
    timeout: int = 20,
    ua: str = DEFAULT_UA,
    cookie: str | None = None,
) -> list[TelegraphItem]:
    endpoints = [
        "https://www.cls.cn/nodeapi/telegraphList?app=CailianpressWeb&last_time=&rn=200",
        "https://www.cls.cn/v1/telegraph?app=CailianpressWeb&rn=200",
    ]

    # 先尝试 JSON 接口
    items: list[TelegraphItem] = []
    for ep in endpoints:
        try:
            text = _request_text(ep, timeout=timeout, ua=ua, cookie=cookie)
            payload = _safe_json_load(text)
            items = _extract_from_json_payload(payload)
            if items:
                break
        except urllib.error.URLError:
            continue

    # 全失败则抓页面
    if not items:
        html = _request_text("https://www.cls.cn/telegraph", timeout=timeout, ua=ua, cookie=cookie)
        items = _extract_from_html(html)

    # 过滤
    if since:
        try:
            since_dt = dt.datetime.fromisoformat(since)
        except ValueError as e:
            raise ValueError("--since 需要 ISO 格式，例如 2026-03-29T08:00:00") from e

        def _is_after(x: TelegraphItem) -> bool:
            if not x.ctime:
                return False
            raw = x.ctime.replace("/", "-").replace("T", " ")
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    return dt.datetime.strptime(raw, fmt) >= since_dt
                except ValueError:
                    continue
            return False

        items = [x for x in items if _is_after(x)]

    if keyword:
        kw = keyword.strip().lower()
        items = [x for x in items if kw in x.title.lower() or kw in x.content.lower()]

    return items[:limit]


def dedupe_items(items: list[TelegraphItem], mode: str) -> list[TelegraphItem]:
    """去重：
    - id: 使用每条电报的唯一 id（推荐，稳定）
    - ctime_content: 使用 时间+内容 作为组合键（接口缺少 id 时兜底）
    """
    if mode not in {"id", "ctime_content"}:
        raise ValueError("dedupe mode 只支持 id 或 ctime_content")

    seen: set[str] = set()
    out: list[TelegraphItem] = []
    for item in items:
        if mode == "id":
            key = item.id or f"{item.ctime}|{item.content}"
        else:
            key = f"{item.ctime}|{item.content}"
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _dump(items: Iterable[TelegraphItem], output: str, as_jsonl: bool) -> str:
    rows = [asdict(x) for x in items]
    if as_jsonl:
        return "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
    if output == "json":
        return json.dumps(rows, ensure_ascii=False, indent=2)
    # text
    chunks: list[str] = []
    for i, r in enumerate(rows, start=1):
        chunks.append(
            f"[{i}] {r.get('ctime', '')}\n"
            f"标题: {r.get('title', '')}\n"
            f"内容: {r.get('content', '')}\n"
            f"来源: {r.get('source', '')}\n"
            f"等级: {r.get('level', '')}\n"
            "-" * 60
        )
    return "\n".join(chunks)


def main() -> int:
    parser = argparse.ArgumentParser(description="抓取财联社电报")
    parser.add_argument("--limit", type=int, default=50, help="最多返回条数，默认 50")
    parser.add_argument("--keyword", type=str, default=None, help="关键词过滤")
    parser.add_argument("--since", type=str, default=None, help="起始时间（ISO 格式），如 2026-03-29T08:00:00")
    parser.add_argument("--timeout", type=int, default=20, help="请求超时秒数")
    parser.add_argument("--ua", type=str, default=DEFAULT_UA, help="自定义 User-Agent")
    parser.add_argument("--cookie", type=str, default=None, help="可选 Cookie（遇到风控可用）")
    parser.add_argument("--format", choices=["text", "json", "jsonl"], default="json", help="输出格式")
    parser.add_argument("--output", type=str, default="", help="输出文件路径；不传则打印到 stdout")
    parser.add_argument("--dedupe-by", choices=["id", "ctime_content"], default="id", help="去重方式，默认 id")

    args = parser.parse_args()

    try:
        items = fetch_telegraph(
            limit=args.limit,
            keyword=args.keyword,
            since=args.since,
            timeout=args.timeout,
            ua=args.ua,
            cookie=args.cookie,
        )
        items = dedupe_items(items, mode=args.dedupe_by)
    except Exception as e:  # noqa: BLE001
        print(f"抓取失败: {e}", file=sys.stderr)
        return 1

    body = _dump(items, output="json" if args.format in ("json", "jsonl") else "text", as_jsonl=args.format == "jsonl")

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(body)
    else:
        print(body)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
