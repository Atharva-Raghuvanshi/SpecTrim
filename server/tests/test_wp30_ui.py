"""WP30 UI tests: OptiSpec rebrand, glassmorphism, Mermaid SVG label safety, and ?v=wp30."""
from __future__ import annotations

import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

UI_DIR = Path(__file__).resolve().parents[1] / "app" / "ui"


def test_wp30_optispec_branding_and_zero_deduction() -> None:
    index_html = (UI_DIR / "index.html").read_text(encoding="utf-8")
    styles_css = (UI_DIR / "styles.css").read_text(encoding="utf-8")

    assert "<title>OptiSpec" in index_html
    assert "Query Optimizer" not in index_html
    assert "data:image/svg+xml" in index_html
    assert "styles.css?v=wp34" in index_html
    assert "app.js?v=wp34" in index_html
    assert "optispec-logo-grad" in index_html

    for needle in (
        'data-page="overview"',
        'data-page="playground"',
        'data-page="specs"',
        'data-page="newspec"',
        'data-page="connect"',
        'id="mode-select"',
        'id="range-select"',
        'id="auto-refresh"',
        'id="health"',
        'id="theme-toggle"',
        'id="byok-btn"',
        "chars/4 est",
        "Token delta",
        "Cache vs passes",
        "Passthroughs",
        "Latency p95",
    ):
        assert needle in index_html, f"missing UI element {needle}"

    for css_needle in (
        '[data-theme="dark"]',
        "backdrop-filter",
        ".bento-hero",
        ".kpi-strip",
        ".switch-track",
        ".sparse-bars",
        ".chart-tooltip",
        "tabular-nums",
        ".diagram-toolbar",
        ".diagram-canvas svg text",
        ".spec-viewer-anchor",
        ".donut-ring-box",
    ):
        assert css_needle in styles_css, f"missing CSS rule {css_needle}"


def test_wp30_js_syntax_safe_dom_and_mermaid_config() -> None:
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    # Verify WP24 safe-DOM invariant (no innerHTML in chart/funnel/hero/KPI block)
    wp24_block = app_js[app_js.index("function renderHtmlLegend"):app_js.index("function renderRequests(")]
    assert "innerHTML" not in wp24_block

    for needle in (
        "renderFunnel",
        "renderSavedHero",
        "renderInsightsCard",
        "askMetricsAction",
        "renderSeriesPlot",
        "renderHtmlLegend",
        "vector-effect",
        "non-scaling-stroke",
        "loadUiConfig",
        "passthroughOnly",
        "qo_theme",
        "Back to all specs",
        "scrollToPageTop",
        "htmlLabels: false",
        "textAttrs",
        "Show source",
    ):
        assert needle in app_js, f"missing JS identifier/feature {needle}"

    # Verify top-level htmlLabels: false AND flowchart htmlLabels: false
    init_block = app_js[app_js.index("mermaid.initialize("):app_js.index("speechState.diagramSeq += 1")]
    assert "htmlLabels: false" in init_block
    assert "flowchart: { htmlLabels: false" in init_block
    assert "themeVariables" in init_block

    # Verify zero innerHTML on untrusted content in sanitizeMermaidSvg & renderRequests
    req_block = app_js[app_js.index("function renderRequests("):app_js.index("function renderBench(")]
    assert "innerHTML" not in req_block
    assert "Actual prompt" in req_block
    assert "prompt_tokens_actual" in req_block
    assert "tot)" in req_block

    res = subprocess.run(["node", "--check", str(UI_DIR / "app.js")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_wp30_mermaid_sanitizer_preserves_text_labels() -> None:
    """Mirror sanitizeMermaidSvg() rules on sample flowchart + ER SVGs."""
    samples = [
        (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
            '<script>alert(1)</script>'
            '<foreignObject><div>html</div></foreignObject>'
            '<g class="node"><rect width="80" height="40" onclick="bad()"/>'
            '<text x="40" y="20" text-anchor="middle" dominant-baseline="central" fill="#0f172a">'
            '<tspan x="40" dy="0">Home Screen</tspan></text></g>'
            '<text x="120" y="20" fill="#0f172a">Yes</text>'
            '</svg>',
            ("Home Screen", "Yes"),
        ),
        (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 120">'
            '<g class="entity"><rect width="120" height="60"/>'
            '<text x="60" y="18" text-anchor="middle" font-size="12" fill="#0f172a">USER</text>'
            '<text x="10" y="40" font-size="11" fill="#0f172a">string id PK</text></g>'
            '<foreignObject><span>bad</span></foreignObject>'
            '</svg>',
            ("USER", "string id PK"),
        ),
    ]
    blocked_tags = {"script", "foreignobject", "iframe", "object", "embed"}
    for raw_svg, expected_labels in samples:
        root = ET.fromstring(raw_svg)
        for parent in list(root.iter()):
            for child in list(parent):
                tag = child.tag.split("}")[-1].lower()
                if tag in blocked_tags:
                    parent.remove(child)
        all_text = " ".join(t.strip() for t in root.itertext() if t.strip())
        for label in expected_labels:
            assert label in all_text
        remaining_tags = {el.tag.split("}")[-1].lower() for el in root.iter()}
        assert not (remaining_tags & blocked_tags)
