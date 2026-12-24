# danga-notes — 단가장부 계산 노트

스펙 · 전기세 · 유지비를 계산해 정리하는 한국어 정적 블로그입니다. GitHub Pages(무료)로
서비스하며, 별도 빌드 서버 없이 `build.py`(Python 3 표준 라이브러리만 사용)로 HTML을
미리 만들어 커밋합니다. GitHub Pages가 `main` 브랜치 루트(`/`)를 그대로 배포합니다.

- 블로그: https://leecw0105-sudo.github.io/danga-notes/
- 유튜브: https://www.youtube.com/@dangajangbu

## 구조

```
src/site.json                    사이트 이름·주소·유튜브 링크 설정
src/links.json                   상품 모음(/links/)에 올릴 상품·쿠팡 링크·고지 문구
src/posts/YYYY-MM-DD-slug.md     글 원본(마크다운 + frontmatter)
build.py                         정적 HTML·sitemap·feed·robots 생성기
assets/style.css                 스타일시트
index.html                       (생성) 글 목록
posts/<slug>/index.html          (생성) 글 페이지
links/index.html                 (생성) 쿠팡 상품 모음 페이지
disclosure.html                  (생성) 대가성 고지 안내
sitemap.xml, feed.xml, robots.txt (생성)
.nojekyll                       (생성) Jekyll 처리 없이 정적 파일 그대로 배포
```

## 새 글 쓰는 법

1. `src/posts/YYYY-MM-DD-slug.md` 파일을 만든다. 파일명과 `slug`는 영문 소문자·숫자·하이픈.
2. frontmatter와 본문을 쓴다.

```
---
title: "글 제목"
date: 2026-12-22
slug: "example-slug"
description: "검색 결과와 SNS 미리보기에 나오는 1~2문장 소개 (160자 이내 권장)."
keywords: ["검색 키워드1", "검색 키워드2"]
affiliate: false
---

본문 첫 문단...

## 1. 소제목

본문...

| 항목 | A | B |
| --- | ---: | ---: |
| 값 | 1 | 2 |

검색 키워드: 검색 키워드1, 검색 키워드2
```

3. `src/posts/`·`build.py`·워크플로 파일을 `main`에 커밋·푸시하면 GitHub Actions(`.github/workflows/build.yml`)가 `python3 build.py`를 실행하고 바뀐 생성 파일만 `danga-notes-bot` 이름으로 `main`에 자동 커밋·푸시한다 → GitHub Pages가 자동 배포.
4. 로컬에서 미리 빌드해 확인하고 싶다면 `python3 build.py` 실행 후 `git add -A && git commit -m "post: ..." && git push`. 빌드가 개인정보·제휴 고지 규칙에 걸리면 Actions 실행이 실패로 멈추고 로그에 이유가 남는다. 봇의 커밋에는 `[skip ci]`가 붙어 자동 빌드가 다시 돌지 않는다.

## 상품 모음(/links/)에 상품 추가하는 법

`src/links.json`의 `products` 배열에 항목을 추가한다. 상단 고지와 상품마다 붙는 쿠팡 파트너스 문구는 `disclosure` 값이다.

```
{
  "tag": "문풍지",
  "name": "상품 이름",
  "summary": "한두 문장 설명 (가격·두께 수치는 넣지 않는다)",
  "button": "쿠팡에서 보기",
  "url": "https://link.coupang.com/a/링크ID",
  "guide_slug": "연결할 글 slug (없으면 생략)",
  "guide_title": "연결할 글 제목"
}
```

- 상품 링크(`link.coupang.com`)는 상무님이 발급한 단축링크만 넣는다. 품절·링크 교체 때는 이 파일만 고친다.
- 글 본문에서 상품 모음 페이지로 가는 링크는 `[상품 모음 페이지](/links/)`처럼 쓴다. 빌드가 사이트 주소를 붙여 연결한다.

## 제휴 CTA 넣는 법

본문 원하는 자리에 `[CTA]` 블록을 둔다. 빌드가 제휴 상품 안내 카드로 바꿔 준다.
(`url`은 https만 가능. 링크가 확정되지 않았으면 `url: PENDING`으로 두면 빌드가 오류로 막아
미확정 링크가 그대로 나가지 않는다 — 실제 링크를 채운 뒤 빌드한다.)

```
[CTA]
kicker: 쿠팡 파트너스
title: 이 글에서 비교한 제품 가격 보기
text: 가격·쿠폰·재고는 확인 시점 기준이며 달라질 수 있습니다.
button: 쿠팡에서 가격 확인
url: https://link.coupang.com/a/링크ID
[/CTA]
```

- 제휴 링크가 들어간 글은 frontmatter에 `affiliate: true`와 `disclosure: "..."` 문구를 반드시
  함께 둔다. 글이 열릴 때 본문 맨 위에 대가성 고지 상자가 자동으로 붙는다.
- 쿠팡 파트너스 고지 문구: `이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.`
- Gumroad·래피드 등 직접 판매 상품은 판매자 본인의 상품임을 disclosure에 적는다.
- 글당 CTA는 1~2개, 같은 링크를 반복하지 않는다. 링크에는 자동으로 `rel="nofollow sponsored"`가 붙는다.
- 헤더·글 하단·푸터에는 유튜브 `단가장부`(@dangajangbu) 채널 링크가 모든 글에 자동으로 들어간다.

## 지켜야 할 규칙 (build.py가 검사)

- **개인·회사 정보 금지**: 실명, 이메일, 회사명, 현장·프로젝트명이 제목·본문에 나오면 빌드가
  오류로 멈춘다. 브랜드명은 `단가장부`만 쓴다.
- **금지어**: 최저가 · 1위 · 역대급 · 살균 · 치료 · 완벽 · 분유 · 의료기기 · 건기식 — 들어가면
  경고가 출력된다.
- **제휴 링크와 대가성 고지**:
  - 본문에 `link.coupang.com` · `coupang.com` · `gumroad.com` · `mavrks.com` 링크가 있으면
    frontmatter에 `affiliate: true` 와 `disclosure: "..."` 문구가 반드시 있어야 한다.
  - 없으면 빌드가 오류로 멈춘다.
  - 제휴 링크가 없는 글은 `affiliate: false`만 두고 대가성 고지를 넣지 않는다.
  - `{{DISCLOSURE}}` 같은 자리표시자는 쓰지 않는다.
- **수치**: 확인하지 못한 값은 `미확인`으로 적고, 확인 시점과 출처를 함께 남긴다.

## 로컬 미리보기

```
python3 build.py --base-url http://localhost:8000/
python3 -m http.server 8000
```

확인 후에는 `python3 build.py`를 다시 실행해 실제 주소
(`src/site.json`의 `base_url`)로 파일을 되돌려 커밋한다.
