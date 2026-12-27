#!/usr/bin/env python3
"""노드(NODE) 정적 블로그 생성기.

src/site.json 과 src/posts/*.md 를 읽어 GitHub Pages 루트에 정적 파일을 만든다.
  python3 build.py                 # site.json 의 base_url 사용
  python3 build.py --base-url URL  # 다른 주소로 미리보기 (예: http://localhost:8000/)
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
POSTS_SRC = SRC / "posts"

PRETENDARD_URL = (
    "https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/"
    "pretendardvariable-dynamic-subset.min.css"
)

# 본문에 이런 링크가 있으면 제휴 글(affiliate: true + disclosure)이어야 한다.
AFFILIATE_HOSTS = ("link.coupang.com", "coupang.com", "gumroad.com", "mavrks.com")
FORBIDDEN_WORDS = ("최저가", "1위", "역대급", "살균", "치료", "완벽", "분유", "의료기기", "건기식")
PRIVATE_TERMS = (
    "이철우",
    "형원이엔지",
    "형원",
    "KENTRA",
    "켄트라",
    "LG이노텍",
    "이노텍",
    "LS전선",
    "LS알스코",
    "케레타로",
    "MQ2",
    "hyoungwon",
    "leecw0105",
    "leecw1207",
    "7778-2660",
    "77782660",
)


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def load_config(base_url_override: str | None) -> dict:
    cfg = json.loads((SRC / "site.json").read_text("utf-8"))
    if base_url_override:
        cfg["base_url"] = base_url_override
    base = cfg["base_url"]
    if not base.endswith("/"):
        base += "/"
    cfg["base_url"] = base
    return cfg


def parse_frontmatter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise ValueError("frontmatter가 없습니다")
    meta: dict = {}
    for raw in m.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not key:
            raise ValueError(f"frontmatter 키 오류: {raw!r}")
        if value == "":
            meta[key] = ""
        elif value.startswith(("\"", "[", "{")):
            meta[key] = json.loads(value)
        elif value in ("true", "false"):
            meta[key] = value == "true"
        else:
            meta[key] = value
    return meta, m.group(2).strip()


def load_posts() -> list[dict]:
    posts = []
    # .md 는 마크다운, .page.html 은 계산기·그림이 든 완성된 한 장(그대로 내보낸다).
    for path in sorted([*POSTS_SRC.glob("*.md"), *POSTS_SRC.glob("*.page.html")]):
        meta, body = parse_frontmatter(path.read_text("utf-8"))
        for need in ("title", "date", "slug", "description"):
            if not meta.get(need):
                raise ValueError(f"{path.name}: frontmatter '{need}' 누락")
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", meta["slug"]):
            raise ValueError(f"{path.name}: slug는 소문자·숫자·하이픈만 씁니다: {meta['slug']!r}")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", meta["date"]):
            raise ValueError(f"{path.name}: date는 YYYY-MM-DD 형식이어야 합니다")
        date.fromisoformat(meta["date"])  # 형식 검증
        keywords = meta.get("keywords") or []
        if isinstance(keywords, str):
            keywords = [k.strip() for k in keywords.split(",") if k.strip()]
        posts.append(
            {
                "source": path.name,
                "page": path.name.endswith(".page.html"),
                "title": meta["title"],
                "date": meta["date"],
                "slug": meta["slug"],
                "description": meta["description"],
                "keywords": keywords,
                "affiliate": bool(meta.get("affiliate", False)),
                "disclosure": meta.get("disclosure", ""),
                "body": body,
            }
        )
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)
    seen = set()
    for p in posts:
        if p["slug"] in seen:
            raise ValueError(f"slug 중복: {p['slug']}")
        seen.add(p["slug"])
    return posts


def check_post(post: dict) -> list[str]:
    """개인정보·금지어·제휴 고지 규칙을 검사한다. 개인정보는 오류, 나머지는 경고."""
    warnings: list[str] = []
    text = f"{post['title']}\n{post['description']}\n{post['body']}"
    for term in PRIVATE_TERMS:
        if term.lower() in text.lower():
            raise ValueError(f"{post['source']}: 개인·회사 정보로 보이는 표현이 있습니다: {term!r}")
    for word in FORBIDDEN_WORDS:
        if word in text:
            warnings.append(f"{post['source']}: 금지어 후보 {word!r}")
    has_affiliate_link = any(host in post["body"] for host in AFFILIATE_HOSTS)
    if has_affiliate_link and not (post["affiliate"] and post["disclosure"].strip()):
        raise ValueError(
            f"{post['source']}: 제휴 링크가 있는데 affiliate: true 와 disclosure 문구가 없습니다"
        )
    if post["affiliate"] and not post["disclosure"].strip():
        raise ValueError(f"{post['source']}: affiliate: true 인데 disclosure 문구가 없습니다")
    if post["affiliate"] and not has_affiliate_link:
        warnings.append(f"{post['source']}: affiliate: true 이지만 본문에 제휴 링크가 없습니다")
    if not post["affiliate"] and "{{DISCLOSURE}}" in post["body"]:
        raise ValueError(f"{post['source']}: {{DISCLOSURE}} 자리표시자를 지우거나 실제 고지 문구로 바꾸세요")
    return warnings


# ---------------------------------------------------------------- markdown

LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
INTERNAL_LINK_RE = re.compile(r"\[([^\]]+)\]\((/[^)\s]*)\)")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
BLOCK_START_RE = re.compile(r"^(## |### |> |\||- |\* |검색 키워드:|\[CTA\])")


def inline(text: str, base: str) -> str:
    """인라인 마크다운(링크, 굵게)을 HTML로 바꾼다. 입력은 원문 마크다운."""
    out = esc(text)

    def link(m: re.Match) -> str:
        label, url = m.group(1), m.group(2)
        return (
            f'<a href="{url}" target="_blank" rel="noopener noreferrer">{label}'
            '<span class="ext" aria-hidden="true"> ↗</span></a>'
        )

    def internal_link(m: re.Match) -> str:
        label, path = m.group(1), m.group(2)
        return f'<a href="{base.rstrip("/")}{path}">{label}</a>'

    out = LINK_RE.sub(link, out)
    out = INTERNAL_LINK_RE.sub(internal_link, out)
    out = BOLD_RE.sub(r"<strong>\1</strong>", out)
    return out


def render_table(rows: list[str], base: str) -> str:
    def cells(row: str) -> list[str]:
        row = row.strip()
        if row.startswith("|"):
            row = row[1:]
        if row.endswith("|"):
            row = row[:-1]
        return [c.strip() for c in row.split("|")]

    header = cells(rows[0])
    align_cells = cells(rows[1])
    aligns: list[str] = []
    for a in align_cells:
        if a.startswith(":") and a.endswith(":"):
            aligns.append("center")
        elif a.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("")
    while len(aligns) < len(header):
        aligns.append("")

    def style(idx: int) -> str:
        a = aligns[idx] if idx < len(aligns) else ""
        return f' style="text-align:{a}"' if a else ""

    all_cells = list(header) + [c for row in rows[2:] for c in cells(row)]
    compact = len(header) <= 3 and all(len(c) <= 22 for c in all_cells)
    wrap_class = "table-wrap table-compact" if compact else "table-wrap"
    parts = [f'<div class="{wrap_class}" role="region" aria-label="비교표" tabindex="0"><table>']
    parts.append("<thead><tr>")
    for i, cell in enumerate(header):
        parts.append(f'<th scope="col"{style(i)}>{inline(cell, base)}</th>')
    parts.append("</tr></thead><tbody>")
    for row in rows[2:]:
        values = cells(row)
        parts.append("<tr>")
        for i in range(len(header)):
            value = values[i] if i < len(values) else ""
            parts.append(f"<td{style(i)}>{inline(value, base)}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    return "".join(parts)


def cta_kicker(url: str) -> str:
    if "coupang.com" in url:
        return "쿠팡 파트너스"
    if "gumroad.com" in url:
        return "Gumroad"
    if "mavrks.com" in url:
        return "래피드"
    return "제휴 안내"


def render_cta(block: dict) -> str:
    """[CTA] ... [/CTA] 블록을 제휴 상품 안내 카드로 렌더한다."""
    url = block.get("url", "").strip()
    if not re.match(r"^https://\S+$", url):
        raise ValueError(f"CTA url은 https 주소여야 합니다(링크 확정 전에는 발행 금지): {url!r}")
    title = block.get("title", "").strip()
    button = block.get("button", "").strip() or "자세히 보기"
    text = block.get("text", "").strip()
    kicker = block.get("kicker", "").strip() or cta_kicker(url)
    if not title:
        raise ValueError("CTA 블록에 title이 없습니다")
    text_html = f'<p class="product-cta-text">{esc(text)}</p>' if text else ""
    return (
        '<aside class="product-cta" aria-label="제휴·광고 안내">'
        f'<p class="product-cta-kicker">{esc(kicker)}</p>'
        f'<p class="product-cta-title">{esc(title)}</p>'
        f"{text_html}"
        f'<a class="btn-cta" href="{esc(url)}" target="_blank" rel="noopener noreferrer nofollow sponsored">'
        f'{esc(button)}<span class="ext" aria-hidden="true"> ↗</span></a>'
        "</aside>"
    )


def render_markdown(md: str, base: str) -> tuple[str, list[str]]:
    lines = md.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    body_keywords: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        if line.startswith("## "):
            out.append(f'<h2 id="{slugify_id(line[3:].strip())}">{inline(line[3:].strip(), base)}</h2>')
            i += 1
            continue
        if line.startswith("### "):
            out.append(f'<h3 id="{slugify_id(line[4:].strip())}">{inline(line[4:].strip(), base)}</h3>')
            i += 1
            continue
        if line.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].startswith(">"):
                buf.append(lines[i].lstrip(">").strip())
                i += 1
            out.append(f"<blockquote><p>{inline(' '.join(x for x in buf if x), base)}</p></blockquote>")
            continue
        if line.strip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            if len(rows) < 2:
                raise ValueError("표 형식이 올바르지 않습니다")
            out.append(render_table(rows, base))
            continue
        if line.startswith(("- ", "* ")):
            items = []
            while i < len(lines) and lines[i].startswith(("- ", "* ")):
                items.append(lines[i][2:].strip())
                i += 1
            out.append("<ul>" + "".join(f"<li>{inline(x, base)}</li>" for x in items) + "</ul>")
            continue
        if line.strip() == "[CTA]":
            block: dict = {}
            i += 1
            while i < len(lines) and lines[i].strip() != "[/CTA]":
                raw = lines[i].strip()
                if raw:
                    key, sep, value = raw.partition(":")
                    if not sep:
                        raise ValueError(f"CTA 블록 줄은 '키: 값' 형식이어야 합니다: {raw!r}")
                    block[key.strip().lower()] = value.strip()
                i += 1
            if i >= len(lines):
                raise ValueError("[CTA] 블록에 [/CTA]가 없습니다")
            i += 1
            out.append(render_cta(block))
            continue
        if line.startswith("검색 키워드:"):
            body_keywords = [k.strip() for k in line.split(":", 1)[1].split(",") if k.strip()]
            chips = "".join(f"<li>{esc(k)}</li>" for k in body_keywords)
            out.append(
                '<div class="post-tags" aria-label="검색 키워드">'
                '<span class="post-tags-label">검색 키워드</span>'
                f"<ul>{chips}</ul></div>"
            )
            i += 1
            continue
        buf = [line.strip()]
        i += 1
        while i < len(lines) and lines[i].strip() and not BLOCK_START_RE.match(lines[i].strip()):
            buf.append(lines[i].strip())
            i += 1
        out.append(f"<p>{inline(' '.join(buf), base)}</p>")
    return "\n".join(out), body_keywords


def slugify_id(text: str) -> str:
    text = re.sub(r"[^\w가-힣\s-]", "", text).strip().lower()
    return re.sub(r"\s+", "-", text)


# ---------------------------------------------------------------- templates

LOGO_SVG = (
    '<svg class="brand-mark" viewBox="0 0 32 32" width="30" height="30" aria-hidden="true">'
    '<rect width="32" height="32" rx="7" fill="#161719"/>'
    '<path d="M9 22.4 16 9.6l7 12.8" fill="none" stroke="#F4F3EF" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
    '<circle cx="16" cy="9.6" r="2.9" fill="#F4F3EF"/>'
    '<circle cx="9" cy="22.4" r="2.9" fill="#F4F3EF"/>'
    '<circle cx="23" cy="22.4" r="2.9" fill="#9EB08D"/></svg>'
)


def json_ld(obj: dict) -> str:
    return (
        '<script type="application/ld+json">'
        + json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")
        + "</script>"
    )


def page_shell(
    cfg: dict,
    *,
    title: str,
    description: str,
    canonical: str,
    body: str,
    og_type: str = "website",
    extra_head: str = "",
    published: str | None = None,
) -> str:
    base = cfg["base_url"]
    site = cfg["name"]
    full_title = title if title in (site, "살림템 모음") else f"{title} | {site}"
    og_image = f"{base}assets/og.jpg"
    article_meta = ""
    if published:
        article_meta = f'\n<meta property="article:published_time" content="{published}T09:00:00+09:00">'
    return f"""<!doctype html>
<html lang="{cfg['language']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="robots" content="index,follow">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:site_name" content="{esc(site)}">
<meta property="og:locale" content="{cfg['locale']}">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:image" content="{esc(og_image)}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{esc(site)}, {esc(cfg['tagline'])}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(description)}">
<meta name="twitter:image" content="{esc(og_image)}">{article_meta}
<link rel="icon" type="image/png" href="{base}assets/profile.png">
<link rel="apple-touch-icon" href="{base}assets/profile.png">
<link rel="alternate" type="application/atom+xml" title="{esc(site)} 피드" href="{base}feed.xml">
<link rel="stylesheet" href="{PRETENDARD_URL}">
<link rel="stylesheet" href="{base}assets/style.css">
{extra_head}
</head>
<body>
<a class="skip-link" href="#content">본문으로 건너뛰기</a>
<a class="hub-strip" href="https://leecw0105-sudo.github.io/">모든 이야기와 영상, 한곳에서 보기 <span aria-hidden="true">→</span></a>
<header class="site-header">
  <div class="wrap header-inner">
    <a class="brand" href="{base}" aria-label="{esc(site)} 홈">
      {LOGO_SVG}
      <span class="brand-text"><span class="brand-name">{esc(site)}</span><span class="brand-sub">{esc(cfg['wordmark_sub'])}</span></span>
    </a>
    <nav class="site-nav" aria-label="주요 메뉴">
      <a class="nav-link" href="{base}">글 목록</a>
      <a class="nav-link" href="{base}links/">상품 모음</a>
      <a class="nav-yt" href="{cfg['youtube_url']}" target="_blank" rel="noopener">
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M21.6 7.2a2.5 2.5 0 0 0-1.76-1.77C18.25 5 12 5 12 5s-6.25 0-7.84.43A2.5 2.5 0 0 0 2.4 7.2 26 26 0 0 0 2 12a26 26 0 0 0 .4 4.8 2.5 2.5 0 0 0 1.76 1.77C5.75 19 12 19 12 19s6.25 0 7.84-.43a2.5 2.5 0 0 0 1.76-1.77A26 26 0 0 0 22 12a26 26 0 0 0-.4-4.8zM10 15V9l5.2 3z"/></svg>
        <span>YouTube · {esc(cfg['youtube_name'])}</span><span class="ext" aria-hidden="true">↗</span>
      </a>
    </nav>
  </div>
</header>
<main id="content" class="wrap main">
{body}
</main>
<footer class="site-footer">
  <div class="wrap footer-inner">
    <div class="footer-cta">
      <p class="footer-cta-kicker">YouTube · {esc(cfg['youtube_name'])}</p>
      <p class="footer-cta-text">숫자로 읽는 미래의 에너지. 짧은 계산 컷으로 정리합니다.</p>
      <a class="btn-yt btn-yt-light" href="{cfg['youtube_url']}" target="_blank" rel="noopener">{esc(cfg['youtube_name'])} 채널 보기 <span class="ext" aria-hidden="true">↗</span></a>
    </div>
    <div class="footer-meta">
      <p class="footer-brand">{esc(site)} <span class="footer-sep">·</span> {esc(cfg['tagline'])}</p>
      <nav class="footer-links" aria-label="사이트 정보">
        <a href="{base}links/">상품 모음</a>
        <a href="{base}feed.xml">RSS</a>
        <a href="{base}sitemap.xml">Sitemap</a>
        <a href="{base}{cfg['disclosure_page']}">대가성 고지 안내</a>
      </nav>
      <p class="footer-note">이 블로그의 일부 글에는 제휴·광고 링크가 포함될 수 있으며, 해당 글에는 대가성 고지를 표시합니다. 가격과 효율 정보는 확인 시점 기준이며 달라질 수 있습니다.</p>
      <p class="footer-copy">© {max(date.today().year, 2026)} {esc(site)}</p>
    </div>
  </div>
</footer>
</body>
</html>
"""


def render_index(cfg: dict, posts: list[dict]) -> str:
    base = cfg["base_url"]
    site = cfg["name"]
    hero = f"""<section class="hero">
  <p class="hero-kicker">{esc(site)} · {esc(cfg['wordmark_sub'])}</p>
  <h1 class="hero-title">{esc(cfg['tagline'])}</h1>
  <p class="hero-lead">{esc(cfg['description'])}</p>
  <a class="btn-yt" href="{cfg['youtube_url']}" target="_blank" rel="noopener">YouTube · {esc(cfg['youtube_name'])} 채널 보기 <span class="ext" aria-hidden="true">↗</span></a>
</section>"""
    if posts:
        cards = []
        for p in posts:
            url = f"{base}posts/{p['slug']}/"
            kws = "".join(f"<li>{esc(k)}</li>" for k in p["keywords"])
            y, m, d = p["date"].split("-")
            cards.append(
                f"""<article class="post-card">
  <p class="post-card-date"><time datetime="{p['date']}">{int(y)}년 {int(m)}월 {int(d)}일</time></p>
  <h2 class="post-card-title"><a href="{url}">{esc(p['title'])}</a></h2>
  <p class="post-card-desc">{esc(p['description'])}</p>
  <ul class="tag-list" aria-label="검색 키워드">{kws}</ul>
  <a class="post-card-more" href="{url}">글 읽기 <span aria-hidden="true">→</span></a>
</article>"""
            )
        body = f"""{hero}
<section class="post-list" aria-label="글 목록">
  <h2 class="section-title">최근 글</h2>
{chr(10).join(cards)}
</section>"""
    else:
        # 글이 0편일 때: 빈 "최근 글" 목록 대신 계산기와 상품 모음 두 곳으로 가는 안내 화면.
        calc_url = f"{base}calculators/electric-blanket-cost/"
        links_url = f"{base}links/"
        body = f"""{hero}
<section class="post-list" aria-label="지금 바로 쓸 수 있는 것">
  <h2 class="section-title">지금 바로 쓸 수 있는 것</h2>
  <p class="post-card-desc">새 글을 준비하고 있습니다. 그동안 아래의 계산기와 상품 모음 두 곳을 바로 써 보세요.</p>
  <article class="post-card">
    <p class="post-card-date">계산기</p>
    <h3 class="post-card-title"><a href="{calc_url}">전기요·히터 전기요금 계산기</a></h3>
    <p class="post-card-desc">기기 한 대를 더 썼을 때 늘어나는 한 달 전력량과 추가 전기요금을 계산합니다.</p>
    <a class="post-card-more" href="{calc_url}">계산기 열기 <span aria-hidden="true">→</span></a>
  </article>
  <article class="post-card">
    <p class="post-card-date">상품 모음</p>
    <h3 class="post-card-title"><a href="{links_url}">쿠팡 상품 모음</a></h3>
    <p class="post-card-desc">노드 NODE 영상에서 다룬 생활용품을 쿠팡에서 다시 찾을 수 있게 모아 둔 페이지입니다.</p>
    <a class="post-card-more" href="{links_url}">상품 모음 보기 <span aria-hidden="true">→</span></a>
  </article>
</section>"""
    ld = json_ld(
        {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": site,
            "url": base,
            "description": cfg["description"],
            "inLanguage": "ko",
        }
    )
    return page_shell(
        cfg,
        title=site,
        description=cfg["description"],
        canonical=base,
        body=body,
        og_type="website",
        extra_head=ld + hub_forward(cfg, bool(posts)),
    )


def hub_forward(cfg: dict, has_posts: bool) -> str:
    """인스타 프로필 링크가 이 화면을 가리키는 동안, 손님을 통합 첫 페이지로 바로 보낸다.

    글이 한 편도 없으면 누구든 넘기고, 글이 생긴 뒤에는 인스타에서 온 손님만 넘긴다.
    주소 끝에 ?stay 를 붙이면 넘기지 않는다(이 화면을 직접 볼 때).
    """
    hub = cfg.get("hub_url") or ""
    if not hub:
        return ""
    rule = "true" if not has_posts else "/instagram/i.test(document.referrer+' '+navigator.userAgent)"
    js = (
        "<script>(function(){if(/[?&]stay\\b/.test(location.search))return;"
        f"if({rule})location.replace({json.dumps(hub)}+location.hash);}})();</script>"
    )
    plain = "" if has_posts else f'\n<noscript><meta http-equiv="refresh" content="0;url={esc(hub)}"></noscript>'
    return "\n" + js + plain


def render_post(
    cfg: dict, post: dict, older: dict | None, newer: dict | None
) -> str:
    base = cfg["base_url"]
    site = cfg["name"]
    url = f"{base}posts/{post['slug']}/"
    html_body, body_keywords = render_markdown(post["body"], base)
    keywords = post["keywords"] or body_keywords
    y, m, d = post["date"].split("-")
    disclosure_html = ""
    if post["affiliate"]:
        disclosure_html = (
            '<aside class="disclosure" role="note">'
            f"<strong>대가성 고지</strong><p>{esc(post['disclosure'])}</p></aside>"
        )
    kw_meta = ""
    if keywords:
        kw_meta = f'\n<meta name="keywords" content="{esc(", ".join(keywords))}">'

    nav_parts = []
    if older:
        nav_parts.append(
            f'<a class="post-nav-prev" href="{base}posts/{older["slug"]}/">'
            f'<span class="post-nav-label">이전 글</span><span class="post-nav-title">{esc(older["title"])}</span></a>'
        )
    if newer:
        nav_parts.append(
            f'<a class="post-nav-next" href="{base}posts/{newer["slug"]}/">'
            f'<span class="post-nav-label">다음 글</span><span class="post-nav-title">{esc(newer["title"])}</span></a>'
        )
    nav_html = ""
    if nav_parts:
        nav_html = f'<nav class="post-nav" aria-label="이전·다음 글">{"".join(nav_parts)}</nav>'

    body = f"""<p class="back-link"><a href="{base}">← 글 목록</a></p>
<article class="post">
  <header class="post-header">
    <p class="post-date"><time datetime="{post['date']}">{int(y)}년 {int(m)}월 {int(d)}일</time></p>
    <h1 class="post-title">{esc(post['title'])}</h1>
  </header>
  {disclosure_html}
  <div class="post-body">
{html_body}
  </div>
</article>
<aside class="yt-cta" aria-label="유튜브 {esc(cfg['youtube_name'])} 안내">
  <div class="yt-cta-copy">
    <p class="yt-cta-kicker">YouTube · {esc(cfg['youtube_name'])}</p>
    <p class="yt-cta-title">계산 과정을 짧은 영상으로 보고 싶다면</p>
    <p class="yt-cta-sub">숫자로 읽는 미래의 에너지. 짧은 계산 컷으로 정리합니다.</p>
  </div>
  <a class="btn-yt" href="{cfg['youtube_url']}" target="_blank" rel="noopener">채널 보기 <span class="ext" aria-hidden="true">↗</span></a>
</aside>
{nav_html}"""
    ld = json_ld(
        {
            "@context": "https://schema.org",
            "@type": "BlogPosting",
            "headline": post["title"],
            "description": post["description"],
            "datePublished": f"{post['date']}T09:00:00+09:00",
            "dateModified": f"{post['date']}T09:00:00+09:00",
            "inLanguage": "ko",
            "mainEntityOfPage": {"@type": "WebPage", "@id": url},
            "url": url,
            "author": {"@type": "Organization", "name": site},
            "publisher": {
                "@type": "Organization",
                "name": site,
                "logo": {"@type": "ImageObject", "url": f"{base}assets/profile.png"},
            },
            "keywords": ", ".join(keywords) if keywords else "",
            "isPartOf": {"@type": "Blog", "name": site, "url": base},
        }
    )
    return page_shell(
        cfg,
        title=post["title"],
        description=post["description"],
        canonical=url,
        body=body,
        og_type="article",
        extra_head=kw_meta + "\n" + ld,
        published=post["date"],
    )


def render_disclosure(cfg: dict, posts: list[dict]) -> str:
    base = cfg["base_url"]
    site = cfg["name"]
    y, m, d = posts[0]["date"].split("-") if posts else ("2026", "01", "01")
    body = f"""<p class="back-link"><a href="{base}">← 글 목록</a></p>
<article class="post">
  <header class="post-header">
    <p class="post-date">안내</p>
    <h1 class="post-title">대가성 고지 안내</h1>
  </header>
  <div class="post-body">
    <p>{esc(site)}는 숫자로 미래의 에너지를 읽는 계산 노트입니다. 이 사이트에 있는 링크는 아래 기준에 따라 표시합니다.</p>
    <h2>쿠팡 파트너스</h2>
    <p>쿠팡 상품 링크가 포함된 글에는 “이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.”라는 고지를 해당 글 본문 처음에 표시합니다.</p>
    <h2>직접 판매하는 디지털 상품</h2>
    <p>이 사이트 운영자가 직접 만든 디지털 상품 링크가 포함된 글에는 해당 상품이 운영자 본인의 상품임을 해당 글에 표시합니다.</p>
    <h2>제휴·광고 링크가 없는 글</h2>
    <p>제휴·광고 링크가 없는 글에는 대가성 고지를 넣지 않습니다.</p>
    <h2>가격과 수치 정보</h2>
    <p>가격·효율·요금 정보는 각 글에 적어 둔 확인 시점 기준이며, 이후 달라질 수 있습니다. 확인하지 못한 값은 ‘미확인’으로 적습니다.</p>
  </div>
</article>
<aside class="yt-cta" aria-label="유튜브 {esc(cfg['youtube_name'])} 안내">
  <div class="yt-cta-copy">
    <p class="yt-cta-kicker">YouTube · {esc(cfg['youtube_name'])}</p>
    <p class="yt-cta-title">계산 과정을 짧은 영상으로 보고 싶다면</p>
    <p class="yt-cta-sub">숫자로 읽는 미래의 에너지. 짧은 계산 컷으로 정리합니다.</p>
  </div>
  <a class="btn-yt" href="{cfg['youtube_url']}" target="_blank" rel="noopener">채널 보기 <span class="ext" aria-hidden="true">↗</span></a>
</aside>"""
    return page_shell(
        cfg,
        title="대가성 고지 안내",
        description=f"{site}의 대가성 고지 기준: 쿠팡 파트너스, 직접 판매 디지털 상품, 가격·수치 정보 안내.",
        canonical=f"{base}{cfg['disclosure_page']}",
        body=body,
    )


NAVER_DISCLOSURE = "이 포스팅은 네이버 쇼핑 커넥트 활동의 일환으로, 판매 발생 시 수수료를 제공받습니다."


def load_links() -> dict:
    return json.loads((SRC / "links.json").read_text("utf-8"))


def render_naver_block(naver: dict) -> tuple[str, str]:
    """네이버 크리에이터샵 컬렉션 칸. links.json 의 naver.url 이 비어 있으면 아무것도 넣지 않는다."""
    url = (naver.get("url") or "").strip()
    if not url:
        return "", ""
    if not re.match(r"^https://([a-z0-9-]+\.)*(naver\.com|naver\.me)/\S+$", url):
        raise ValueError(f"links.json naver.url 은 네이버 https 주소여야 합니다: {url!r}")
    disclosure = (naver.get("disclosure") or "").strip()
    if disclosure != NAVER_DISCLOSURE:
        raise ValueError("links.json naver.disclosure 는 네이버 공식 문구와 글자 그대로 같아야 합니다")
    card = (
        '\n<aside class="product-cta" aria-label="제휴·광고 안내">'
        '<p class="product-cta-kicker">광고 · 네이버 쇼핑 커넥트 · 상품 모음</p>'
        f'<p class="product-cta-title">{esc(naver["name"])}</p>'
        f'<p class="product-cta-text">{esc(naver["summary"])}</p>'
        f'<a class="btn-cta" href="{esc(url)}" target="_blank" rel="noopener noreferrer nofollow sponsored">'
        f'{esc(naver.get("button") or "네이버에서 보기")}<span class="ext" aria-hidden="true"> ↗</span></a>'
        "</aside>"
    )
    return f"\n    <p>{esc(disclosure)}</p>", card


def render_links(cfg: dict) -> str:
    """상품 모음 페이지 상단에 제휴 고지를 한 번씩 표시한다."""
    base = cfg["base_url"]
    site = cfg["name"]
    data = load_links()
    disclosure = data["disclosure"].strip()
    if not disclosure:
        raise ValueError("links.json disclosure 문구가 비어 있습니다")
    cards = []
    for p in data["products"]:
        url = p["url"].strip()
        if not re.match(r"^https://\S+$", url):
            raise ValueError(f"links.json 상품 url은 https 주소여야 합니다: {url!r}")
        guide_html = ""
        if p.get("guide_slug"):
            guide_html = (
                f'<p class="links-guide"><a href="{base}posts/{p["guide_slug"]}/">'
                f'{esc(p["guide_title"])} <span aria-hidden="true">→</span></a></p>'
            )
        rel = 'target="_blank" rel="noopener noreferrer nofollow sponsored"'
        pic = ""
        if p.get("image"):
            w, h = p.get("image_size") or [1080, 810]
            note = f'<span class="shop-note">{esc(p["image_note"])}</span>' if p.get("image_note") else ""
            pic = (
                f'<a class="shop-pic" href="{esc(url)}" {rel}>'
                f'<img src="{base}{esc(p["image"])}" width="{w}" height="{h}" alt="{esc(p.get("image_alt") or p["name"])}">{note}</a>'
            )
        brand = f'<span class="shop-brand">{esc(p["brand"])}</span>' if p.get("brand") else ""
        cards.append(
            '<aside class="shop-card" aria-label="제휴·광고 안내">'
            f'{pic}<div class="shop-copy">'
            f'<p class="product-cta-kicker">광고 · 쿠팡 파트너스 · {esc(p["tag"])}</p>'
            f'<p class="shop-title"><a href="{esc(url)}" {rel}>{esc(p["name"])}</a></p>'
            f'<p class="product-cta-text">{esc(p["summary"])}{brand}</p>'
            f'<a class="btn-cta" href="{esc(url)}" {rel}>'
            f'{esc(p.get("button") or "쿠팡에서 값 보기")}<span class="ext" aria-hidden="true"> ↗</span></a>'
            f'{guide_html}'
            "</div></aside>"
        )
    naver_top, naver_card = render_naver_block(data.get("naver") or {})
    hub = (cfg.get("hub_url") or base).strip()
    shops = "쿠팡과 네이버에서" if naver_card else "쿠팡에서"
    body = f"""<p class="back-link"><a href="{hub}">← 첫 페이지로</a></p>
<article class="post">
  <header class="post-header">
    <p class="post-date">{esc(data.get("kicker") or "상품 모음")}</p>
    <h1 class="post-title">{esc(data["title"])}</h1>
  </header>
  <aside class="disclosure links-disclosure" role="note">
    <p>{esc(disclosure)}</p>{naver_top}
  </aside>
  <div class="post-body">
    <p>{esc(data["intro"])}</p>
    {chr(10).join(cards)}{naver_card}
  </div>
</article>
<aside class="yt-cta" aria-label="통합 첫 페이지 안내">
  <div class="yt-cta-copy">
    <p class="yt-cta-kicker">오빗웍스</p>
    <p class="yt-cta-title">오빗웍스의 영상도 한곳에서 보세요</p>
    <p class="yt-cta-sub">에너지, 유물, 멕시코 이야기, 영화와 음악까지 채널별로 모아 두었습니다.</p>
  </div>
  <a class="btn-yt" href="{hub}">영상 보러 가기 <span aria-hidden="true">→</span></a>
</aside>"""
    return page_shell(
        cfg,
        title=data["title"],
        description=f"영상에서 다룬 생활용품을 {shops} 다시 찾을 수 있게 모아 두었습니다.",
        canonical=f"{base}links/",
        body=body,
    )


def render_404(cfg: dict) -> str:
    base = cfg["base_url"]
    body = f"""<section class="hero">
  <p class="hero-kicker">404</p>
  <h1 class="hero-title">찾으시는 페이지가 없습니다</h1>
  <p class="hero-lead">주소를 다시 확인하시거나 글 목록으로 돌아가 주세요.</p>
  <a class="btn-yt" href="{base}">글 목록으로 <span aria-hidden="true">→</span></a>
</section>"""
    return page_shell(
        cfg,
        title="페이지를 찾을 수 없습니다",
        description="찾으시는 페이지가 없습니다.",
        canonical=base,
        body=body,
    )


def render_sitemap(cfg: dict, posts: list[dict]) -> str:
    base = cfg["base_url"]
    latest = posts[0]["date"] if posts else "2026-01-01"
    urls = [
        f"  <url><loc>{esc(base)}</loc><lastmod>{latest}</lastmod><changefreq>daily</changefreq><priority>1.0</priority></url>"
    ]
    for p in posts:
        urls.append(
            f"  <url><loc>{esc(base)}posts/{p['slug']}/</loc><lastmod>{p['date']}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.8</priority></url>"
        )
    urls.append(
        f"  <url><loc>{esc(base)}links/</loc><lastmod>{latest}</lastmod>"
        "<changefreq>weekly</changefreq><priority>0.7</priority></url>"
    )
    urls.append(
        f"  <url><loc>{esc(base)}{cfg['disclosure_page']}</loc><lastmod>{latest}</lastmod>"
        "<changefreq>yearly</changefreq><priority>0.2</priority></url>"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + "\n</urlset>\n"
    )


def render_feed(cfg: dict, posts: list[dict]) -> str:
    base = cfg["base_url"]
    site = cfg["name"]
    latest = posts[0]["date"] if posts else "2026-01-01"
    entries = []
    for p in posts:
        url = f"{base}posts/{p['slug']}/"
        # 한 장짜리 글은 피드에 요약만 싣는다(스크립트와 그림이 깨진다).
        html_body = f"<p>{esc(p['description'])}</p>" if p["page"] else render_markdown(p["body"], base)[0]
        entries.append(
            f"""  <entry>
    <title>{esc(p['title'])}</title>
    <link href="{esc(url)}" rel="alternate" type="text/html"/>
    <id>{esc(url)}</id>
    <published>{p['date']}T09:00:00+09:00</published>
    <updated>{p['date']}T09:00:00+09:00</updated>
    <summary type="text">{esc(p['description'])}</summary>
    <content type="html">{esc(html_body)}</content>
  </entry>"""
        )
    return f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="ko">
  <title>{esc(site)} | {esc(cfg['tagline'])}</title>
  <subtitle>{esc(cfg['description'])}</subtitle>
  <link href="{esc(base)}feed.xml" rel="self" type="application/atom+xml"/>
  <link href="{esc(base)}" rel="alternate" type="text/html"/>
  <id>{esc(base)}</id>
  <updated>{latest}T09:00:00+09:00</updated>
  <author><name>{esc(site)}</name></author>
  <rights>© {site}</rights>
{chr(10).join(entries)}
</feed>
"""


def render_robots(cfg: dict) -> str:
    return f"User-agent: *\nAllow: /\n\nSitemap: {cfg['base_url']}sitemap.xml\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=None, help="site.json의 base_url 덮어쓰기")
    args = ap.parse_args()

    cfg = load_config(args.base_url)
    posts = load_posts()
    warnings: list[str] = []
    for p in posts:
        warnings.extend(check_post(p))

    base = cfg["base_url"]
    weak = base in ("", None)
    if weak:
        raise ValueError("base_url이 비어 있습니다")
    urlparse(base)

    out_index = render_index(cfg, posts)
    (ROOT / "index.html").write_text(out_index, "utf-8")

    posts_dir = ROOT / "posts"
    posts_dir.mkdir(exist_ok=True)
    slugs = {p["slug"] for p in posts}
    for old in sorted(posts_dir.iterdir()):
        if old.is_dir() and old.name not in slugs:
            shutil.rmtree(old)
    for idx, p in enumerate(posts):
        newer = posts[idx - 1] if idx > 0 else None
        older = posts[idx + 1] if idx + 1 < len(posts) else None
        d = posts_dir / p["slug"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(p["body"].lstrip().replace("{{BASE}}", base) if p["page"] else render_post(cfg, p, older, newer), "utf-8")

    links_dir = ROOT / "links"
    links_dir.mkdir(exist_ok=True)
    (links_dir / "index.html").write_text(render_links(cfg), "utf-8")

    (ROOT / cfg["disclosure_page"]).write_text(render_disclosure(cfg, posts), "utf-8")
    (ROOT / "404.html").write_text(render_404(cfg), "utf-8")
    (ROOT / "sitemap.xml").write_text(render_sitemap(cfg, posts), "utf-8")
    (ROOT / "feed.xml").write_text(render_feed(cfg, posts), "utf-8")
    (ROOT / "robots.txt").write_text(render_robots(cfg), "utf-8")
    (ROOT / ".nojekyll").write_text("", "utf-8")

    for w in warnings:
        print("WARN:", w)
    print(f"built {len(posts)} post(s) for {base}")
    for p in posts:
        print(f"  post: {base}posts/{p['slug']}/  ({p['date']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
