"""Static, escaped daily report and archive HTML. No JS dependency."""
from datetime import date
from html import escape
from urllib.parse import quote, urlsplit


def esc(v):
    return escape(str(v if v is not None else ""), quote=True)


def arr(obj):
    return obj if isinstance(obj, list) else []


def valid_date(v):
    if not isinstance(v, str):
        return False
    try:
        return len(v) == 10 and date.fromisoformat(v).isoformat() == v
    except ValueError:
        return False


def safe_url(v):
    if not isinstance(v, str):
        return None
    try:
        u = urlsplit(v)
        return v if u.scheme == "https" and u.hostname and not u.username and not u.password else None
    except ValueError:
        return None


def count(v):
    return str(v) if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else "未知"


def stamp(v):
    return esc(v) if isinstance(v, str) and v else "未知"


def status(v):
    return {
        "success": "本轮采集成功", "ok": "本轮采集成功",
        "partial": "部分来源失败", "partial_success": "部分来源失败",
        "failed": "本轮采集失败", "error": "本轮采集失败",
        "not_checked": "本轮未查", "legacy_snapshot": "历史索引",
    }.get(v, "采集状态未知")


def event_link(group):
    event_id = group.get("event_id")
    if group.get("review_status") != "explicit" or not isinstance(event_id, str) or not event_id:
        return ""
    return '<a class="event-link" href="../../?event=' + quote(event_id, safe="") + '#event-panel">查看已审事件的关联出处 ↗</a>'


def report_link(rep):
    url = safe_url(rep.get("url"))
    label = esc(rep.get("title") or "未命名报道")
    if url:
        # A verified publication date alone does not verify the origin link.
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{label}</a>'
    return label


def report_item(rep):
    role = {
        "official_origin": "官方发布", "publisher": "发布者报道",
        "repost": "转载报道", "related": "相关报道",
        "aggregator": "聚合入口", "unreviewed": "角色未标注",
    }.get(rep.get("role"), "角色未标注")
    link_status = rep.get("link_status")
    link_url = safe_url(rep.get("url"))
    host = urlsplit(link_url).hostname if link_url else ""
    aggregate = rep.get("role") == "aggregator" or link_status in ("aggregator", "search") or host in ("news.google.com", "bing.com", "www.bing.com")
    link_label = "聚合待核" if aggregate else "已核来源链接" if link_status == "direct_verified" and link_url else "发布者链接待核" if link_status == "publisher_unverified" else "链接状态待核"
    content_type = {
        "policy_document": "政策原文", "policy_explainer": "政策解读",
        "policy_related_report": "政策相关报道", "case_report": "案例与报道",
    }.get(rep.get("content_type"), "内容类型待核")
    published = rep.get("published_date")
    confirmed = rep.get("date_status") == "confirmed" and valid_date(published)
    date_text = esc(published) + "（网页发布）" if confirmed else "待核"
    seen = stamp(rep.get("first_seen_at"))
    title = report_link(rep)
    # Missing or machine-generated placeholder introductions are never promoted.
    raw_summary = rep.get("summary")
    summary = raw_summary.strip() if isinstance(raw_summary, str) else ""
    if not summary or summary.startswith(("暂无", "自动收录", "标题导读", "待核", "无摘要")):
        summary_html = '<p class="muted">暂无可用正文简介，请核对索引出处。</p>'
    else:
        summary_status = rep.get("summary_status")
        editorial = summary_status == "reviewed_summary" or rep.get("summary_origin") == "editorial" or rep.get("summary_style") == "paraphrase"
        summary_label = "据来源整理（非原创）" if editorial else "来源摘录" if summary_status == "source_excerpt" else "索引简介（核验状态未知）"
        summary_html = f'<p class="excerpt"><span class="small-label">{summary_label}</span>{esc(summary)}</p>' 
    issued = rep.get("document_date")
    issue_html = f'<p class="metadata">文件落款：{esc(issued)}（非网页发布日期）</p>' if valid_date(issued) else ""
    evidence = rep.get("evidence")
    evidence_html = f'<p class="evidence">来源证据：{esc(evidence)}</p>' if isinstance(evidence, str) and evidence.strip() else ""
    detail_url = safe_url(rep.get('url'))
    detail_link = '<a class="event-link" href="../../?report=' + quote(detail_url,safe='') + '#report-detail-panel">进入案例 · 查看当前自动详解状态 ↗</a>' if detail_url else ''
    source_name = esc(rep.get("source") or "来源未知")
    origin = rep.get('entry_origin')
    origin_html = '<span class="tag neutral">事件补充来源</span>' if origin in ('supplemental','event_supplemental','event_supplement','supplemental_report','event_source','supplemental_source') else ''
    return f'''<li class="report-item"><div class="labels"><span class="tag">{esc(content_type)}</span><span class="tag neutral">{esc(role)}</span><span class="tag neutral">{esc(link_label)}</span>{origin_html}</div><h4>{title}</h4>
    <p class="metadata">来源：{source_name} · 发布日期：{date_text} · 首次收录：{seen}（不是发布日期）</p>{issue_html}{summary_html}{evidence_html}{detail_link}</li>'''


def section(title, code, description, groups, count_text, empty):
    chunks = []
    for group in arr(groups):
        if not isinstance(group, dict):
            continue
        reports = [r for r in arr(group.get("reports")) if isinstance(r, dict)]
        if not reports:
            continue
        title_text = esc(group.get("event_title") or "单篇报道")
        reviewed = group.get("review_status") == "explicit"
        heading = f'<h3>{title_text}</h3>' if reviewed else '<h3>独立线索（未确认归并）</h3>'
        mark = '<span class="group-label">已审归并 · 不代表独立认证</span>' if reviewed else '<span class="group-label">待核单篇或未审组</span>'
        chunks.append(f'<article class="report-group">{mark}{heading}{event_link(group)}<ul class="report-list">{"".join(report_item(r) for r in reports)}</ul></article>')
    content = "".join(chunks) or '<p class="empty">' + esc(empty) + '</p>'
    return f'''<section class="report-section" id="{code}"><div class="section-heading"><p class="eyebrow">{code.upper()}</p><h2>{esc(title)}</h2><span class="section-count">{esc(count_text)}</span></div><p class="section-description">{esc(description)}</p>{content}</section>'''


def page(title, page_body, index=False):
    # Relative assets allow static local HTTP preview and production GitHub Pages.
    css = "./style.css" if index else "../style.css"
    home = "../" if index else "../../"
    archive = "./" if index else "../"
    return f'''<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="首创观察经济金融创新日报与历史索引"><title>{esc(title)} · 首创观察</title>
<link rel="stylesheet" href="{css}?v=report-2"><link rel="icon" type="image/svg+xml" href="{home}favicon.svg"></head>
<body><a class="skip" href="#report-main">跳到正文</a><header class="page-header"><div class="wrap header-flex"><a class="brand" href="{home}"><span class="mark" aria-hidden="true">Ｆ</span><span>首创观察<small>FINFIRST / 日报</small></span></a>
<nav aria-label="日报导航"><a href="{home}">案例库</a><a href="{archive}">日报索引</a><a href="https://apasserbyx.github.io/">漫游实验室</a></nav></div></header>
<main class="wrap" id="report-main">{page_body}</main>
<footer class="wrap footer"><p><strong>首创观察</strong> · 经济金融创新情报索引</p><p>资料用于研究参考，首创、全国首单等说法沿用来源口径，不等于独立核实或投资建议。</p><p class="print-help">按 Ctrl＋P（手机浏览器选择打印）可打印或另存 PDF；报告为网页，不是已生成的 PDF 或 Word 文件。</p><a href="{home}">返回案例库</a> · <a href="{home}#coverage">查看当前原文覆盖对照（非该日回溯指标）</a></footer>
</body></html>'''


def automatic_detail_section(data):
    details = data.get("automatic_details")
    details = details if isinstance(details, dict) else {}
    available = details.get("available") is True
    count_text = count(details.get("count")) if available else "未知"
    cards = []
    if available:
        for entry in arr(details.get("newly_readable")):
            if not isinstance(entry, dict):
                continue
            case_url = safe_url(entry.get("url"))
            source_url = safe_url(entry.get("source_url")) or case_url
            if not case_url:
                continue
            label = esc(entry.get("title") or "公开来源详解")
            state = {"ready": "可读资料", "partial": "部分资料"}.get(entry.get("status"), "提取状态待核")
            case_link = '../../?report=' + quote(case_url, safe='') + '#report-detail-panel'
            direct_link = f'<a class="event-link" href="{esc(source_url)}" target="_blank" rel="noopener noreferrer">原文出处 ↗</a>' if source_url else ""
            cards.append(f'<article class="report-group"><span class="group-label">{esc(state)} · 自动原文提取</span><h3><a href="{case_link}">{label}</a></h3><p class="metadata">来源：{esc(entry.get("source") or "见原文")} · 首次获得正文信息：{stamp(entry.get("first_detail_at"))}（非发布日期）</p><a class="event-link" href="{case_link}">进入案例 · 查看当前自动详解 ↗</a> {direct_link}</article>')
    if not available:
        empty = '<p class="empty">该日报未取得自动详解的历史提取时间记录，数量未知；不将后来生成的详解冒充该日新增。</p>'
    elif details.get("count") == 0:
        empty = '<p class="empty">已留存的自动详解索引中，本日首次提取可读正文信息为 0 条；不代表全网没有报道。</p>'
    else:
        empty = '<p class="empty">尚无可安全展示的详解入口；请核对索引记录。</p>'
    return f'''<section class="report-section" id="automatic-details"><div class="section-heading"><p class="eyebrow">AUTOMATIC DETAILS</p><h2>本日首次提取的正文信息</h2><span class="section-count">{count_text} 条详解</span></div>
    <p class="section-description">单独记录自动详解首次获得可定位正文信息的北京时间，不是本日报道发布时间、新发现条目或事件新增证据；不加入上方三个报道统计。自动提取不等于人工校对或独立验证首创。</p><p class="metadata">详解索引扫描时间：{stamp(details.get("detail_scan_at"))}</p>{"".join(cards) or empty}</section>'''


def render_report(data):
    d = data.get("date")
    title = f"{d} 日报" if valid_date(d) else "日报（日期未知）"
    c = data.get("counts") or {}
    sections = data.get("sections") or {}
    coverage = data.get("coverage") or {}
    counts = (
        ("确认发布报道", "publication_reports", "按网页发布日期"),
        ("审定发布事件组", "publication_events", "经审阅归并，非新增独立事件证明"),
        ("新发现报道", "new_reports", "首次收录，非当天发布"),
        ("新增已核证据", "progress_reports", "既有事件的证据更新"),
    )
    metrics = "".join(f'<div class="metric"><span>{esc(label)}</span><strong>{count(c.get(k))}</strong><small>{esc(detail)}</small></div>' for label, k, detail in counts)
    published_breakdown = f'主案例库 {count(c.get("publication_index_reports"))} 条 ＋ 已审事件的补充来源 {count(c.get("publication_supplemental_reports"))} 条（两者都是报道链接，不是新增事件数）。'
    historical = "按当前索引回溯重建；不是当年实时留存的日报。" if data.get("kind") == "snapshot_reconstruction" else "日报由记录的索引快照生成。"
    failed = coverage.get("scan_status") in ("partial", "partial_success", "failed", "error", "not_checked", None)
    caveat = "采集不完整或状态未知，零条不代表实际没有报道。" if failed else "索引覆盖有限，零条仅指本索引中没有匹配记录，不代表社会上没有相关报道。"
    notes = "".join(f'<li>{esc(n)}</li>' for n in arr(data.get("notes")) if n is not None)
    date_nav = '<a href="../">查看历史日报 ↗</a>'
    for key, label in (("previous_date", "上一日报"), ("next_date", "下一日报")):
        if valid_date(data.get(key)):
            date_nav += f'<a href="../{esc(data[key])}/">{label} {esc(data[key])} ↗</a>'
    body = f'''<section class="hero"><p class="eyebrow">FINFIRST DAILY / 北京时间</p><h1>{esc(title)}</h1><p>区分当天发布、新发现的历史或待核报道，以及既有事件新增证据。</p><div class="report-navigation">{date_nav}</div></section>
<section class="coverage" aria-label="索引数据口径"><strong>{esc(status(coverage.get("scan_status")))}</strong><p>{esc(historical)} {esc(caveat)}</p><p class="metadata">索引截至：{stamp(data.get("as_of"))} · 报告生成：{stamp(data.get("generated_at"))} · 最近采集尝试：{stamp(coverage.get("attempted_at"))} · 最近成功：{stamp(coverage.get("last_success"))}</p></section>
<section class="metrics" aria-label="日报统计">{metrics}</section><p class="metric-note">三类按已确认发布、既有事件新增已核证据、首次发现历史／待核报道的优先级互斥分配，不重复计算同一条报道。审定事件组不等于现实中新发生的独立事件数或独立证据数。</p>
<nav class="section-nav" aria-label="跳转日报栏目"><a href="#published">01 当天确认发布</a><a href="#discovered">02 其他日期新发现</a><a href="#evidence">03 既有事件新增证据</a><a href="#automatic-details">自动详解补充</a></nav>
{section("当天确认发布", "published", "只收已确认网页发布日期为本日的报道；文件落款日期与发布时间分开，聚合标题不冒充政策原文。 "+published_breakdown, sections.get("published"), f'{count(c.get("publication_reports"))} 条报道 · {count(c.get("publication_events"))} 个审定事件组', "本索引暂无本日已确认发布记录。"+caveat)}
{section("新发现：历史报道或日期待核", "discovered", "首次观察到但网页发布日期较早、不同或尚未核实的报道；不把历史报道当成本日发布，也不回填未知收录时间。", sections.get("new_discoveries"), f'{count(c.get("new_reports"))} 条报道', "暂无符合该口径的新发现。历史首次收录未知的条目未回填。")}
{section("既有事件新增已核证据", "evidence", "只展示符合新增已核证据口径的既有事件报道；同源转载、聚合别名和重复链接不冒充独立证据。", sections.get("new_evidence"), f'{count(c.get("progress_reports"))} 条证据报道 · {count(c.get("progress_event_groups"))} 个审定事件组', "暂无新增已核证据记录（不能据此认定事件无后续）。")}
{automatic_detail_section(data)}
<section class="coverage"><h2>统计与使用说明</h2><ul>{notes}<li>所有“首创”仍以来源表述为准，未独立认定。</li><li>日报反映已收录索引，不等于全网完整统计。</li></ul></section>'''
    return page(title, body)


def render_index(index):
    entries = [(e, e.get("date")) for e in arr(index.get("dates")) if isinstance(e, dict) and valid_date(e.get("date"))]
    entries.sort(key=lambda x: x[1], reverse=True)
    cards = []
    seen = set()
    for e, d in entries:
        if d in seen:
            continue
        seen.add(d)
        cards.append(f'''<article class="archive-row"><div><span class="eyebrow">DAILY REPORT</span><h2><a href="./{esc(d)}/">{esc(d)} 日报 ↗</a></h2><p class="metadata">{esc(status(e.get("status")))} · 索引截至 {stamp(e.get("as_of"))} · 回溯重建快照</p></div><p class="archive-counts">已发布 {count(e.get("publication_reports"))} · 新发现 {count(e.get("new_reports"))} · 新增证据 {count(e.get("progress_reports"))}</p></article>''')
    if not cards:
        cards = ['<p class="empty">暂无可用日报归档；案例库仍可按日期浏览。</p>']
    latest = index.get("latest_date")
    new_link = f'<a class="primary" href="./{esc(latest)}/">打开最新日报 {esc(latest)} ↗</a>' if valid_date(latest) and latest in seen else ""
    body = f'''<section class="hero"><p class="eyebrow">FINFIRST / DAILY ARCHIVE</p><h1>首创观察 · 日报索引</h1><p>按北京时间归档，区分已确认发布、历史新发现与事件新增已核证据。历史报告由索引快照回溯重建，不冒充当时实时报告。</p><div class="report-navigation">{new_link}<a href="../">按日期查看案例库 ↗</a></div></section>
<section class="coverage"><strong>日报覆盖说明</strong><p>更新时间：{stamp(index.get("generated_at"))}。已归档 {len(seen)} 个日期。零条仅表示索引暂无满足条件的内容，来源失败或未查时不代表没有新闻。</p></section>
<section class="archive" aria-label="历史日报"><h2>历史日报</h2>{"".join(cards)}</section>'''
    return page("日报索引", body, index=True)
