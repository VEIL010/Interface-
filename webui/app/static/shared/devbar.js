/* DB 등록 · 등록 DB 검색처럼 Jinja 를 쓰지 않는 화면의 맨 위 탭 메뉴.
 * templates/shared/_devbar.html 과 같은 마크업을 그린다. 모드 목록은 webui/app/modes.py 와 같다. */
(() => {
  "use strict";
  const MODES = [{ key: "heart", name: "심장질환", count: 13 }, { key: "diabetes", name: "당뇨", count: 15 }];
  const DRAFTS = [{ key: "c", letter: "C", name: "단계형 가이드" }, { key: "d", letter: "D", name: "벤치마크 콘솔" }];
  const asked = new URLSearchParams(location.search).get("dataset");
  const mode = MODES.find((m) => m.key === asked) || MODES[0];
  const query = `?dataset=${mode.key}`;
  const path = location.pathname;
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  };
  const link = (cls, href, text, title, current) => {
    const a = el("a", cls, text);
    a.href = href;
    if (title) a.title = title;
    if (current) a.setAttribute("aria-current", current);
    return a;
  };
  const header = el("header", "gnav");
  const inner = el("div", "gnav__in");
  inner.append(el("span", "gnav__brand", "Blind-Match"));
  const tabs = el("nav", "gnav__tabs");
  tabs.setAttribute("aria-label", "화면 전환");
  DRAFTS.forEach((d) => tabs.append(link("gnav__tab", `/drafts/${d.key}${query}`, d.name, `시안 ${d.letter}`)));
  tabs.append(link("gnav__tab", `/datasets/register${query}`, "DB 등록", "CSV 데이터셋 일괄 등록", path.endsWith("/register") ? "page" : null));
  tabs.append(link("gnav__tab", `/datasets/${query}`, "등록 DB 검색", "등록본 전처리기로 검색", path.replace(/\/+$/, "") === "/datasets" ? "page" : null));
  inner.append(tabs);
  const end = el("div", "gnav__end");
  const modes = el("span", "gnav__modes");
  modes.setAttribute("role", "group");
  modes.setAttribute("aria-label", "데이터셋");
  MODES.forEach((m) => modes.append(link("", `${path}?dataset=${m.key}`, m.name, `${m.name} · 의료 속성 ${m.count}개`, m.key === mode.key ? "true" : null)));
  end.append(modes);
  inner.append(end);
  header.append(inner);
  document.body.prepend(header);
})();
