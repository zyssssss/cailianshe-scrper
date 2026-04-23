# cailianshe-scrper
给我的openclaw用于抓取财联社电报的skilll，可以稳定输出。

## 脚本
新增 `cls_telegraph_scraper.py`，默认只依赖 Python 标准库。

### 快速开始
```bash
python cls_telegraph_scraper.py --limit 20 --format json
```

### 常用参数
- `--limit`：返回条数上限，默认 `50`
- `--keyword`：关键词过滤（会匹配标题和内容）
- `--since`：按起始时间过滤，ISO 格式，例如 `2026-03-29T08:00:00`
- `--format`：`text` / `json` / `jsonl`
- `--output`：输出到文件，不传则打印到终端
- `--cookie`：可选，遇到风控时可传 Cookie
- `--ua`：自定义 User-Agent
- `--dedupe-by`：去重方式，`id`（默认）或 `ctime_content`

### 示例
```bash
# 抓最近 30 条并输出为 jsonl
python cls_telegraph_scraper.py --limit 30 --format jsonl --output telegraph.jsonl

# 抓取包含“美联储”的电报
python cls_telegraph_scraper.py --keyword 美联储 --format text

# 导出 txt 文件（你现在这个需求）
python cls_telegraph_scraper.py --format text --output telegraph.txt
```

> 说明：CLS 页面/API 可能会随时间变化，如果遇到 403 或字段变更，可提供有效 Cookie 或更新候选接口地址。

## 去重方式说明（带例子）
- `id`：电报唯一编号（通常由财联社接口生成），适合做主去重键。  
  例如两条记录分别是：
  - `id=2488771, ctime=2026-03-29 10:01:02, content=...`
  - `id=2488771, ctime=2026-03-29 10:01:02, content=...`
  因为 `id` 相同，第二条会被去掉。

- `ctime_content`：用 `发布时间 + 正文内容` 组成键（`{ctime}|{content}`），适合接口没有 id 或 id 缺失时。  
  例如：
  - `ctime=2026-03-29 10:01:02, content=美股三大指数集体高开...`
  - `ctime=2026-03-29 10:01:02, content=美股三大指数集体高开...`
  即使没 id，也会被识别为重复。

## 关于 `chrome://downloads/`
`chrome://downloads/` 是浏览器本地页面，不是可被脚本直接 HTTP 抓取的公网 URL。  
当前脚本是抓 `https://www.cls.cn/telegraph`，然后把结果保存为 txt；这就是你现在要测试的方式。
