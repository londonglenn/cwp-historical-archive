"""Local reading copies. Internal links lead to the simulated source register."""

import re
from html import escape
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from cwp.models import Period
from cwp.reports import EMPTY, content, eligible, validate


def export(s, report, edition, folder=Path("exports")):
    p = s.get(Period, report.period_id)
    scope = report.scope
    sources = validate(s, edition, eligible(s, report.season_id, p, scope))
    sections = content(s, edition)
    refs = list(dict.fromkeys(line["ref"] for lines in sections.values() for line in lines))
    title = {"world": "World Historical Review", "newspaper": "The International Record"}.get(
        scope, f"{scope} • Country Report"
    )
    span = ("January – June" if p.half == 1 else "July – December") + f" {p.year}"
    stamp = f"FICTIONAL DEMO   /   {edition.state.upper()}   /   REV. {edition.number}"
    name = re.sub("[^a-zA-Z0-9-]+", "-", scope).lower()
    stem = f"{p.year}-H{p.half}-{name}-r{edition.number}-{edition.state}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (stem + ".pdf")
    md = [f"# {title}", span, stamp]
    news = scope == "newspaper"
    navy = "#162D43"
    red = "#88382C"
    story = []

    def para(txt, font, size, color=navy, after=7, keep=False):
        style = ParagraphStyle(
            "archive",
            fontName=font,
            fontSize=size,
            leading=size * 1.28,
            textColor=HexColor(color),
            spaceAfter=after,
            keepWithNext=keep,
            allowOrphans=False,
        )
        story.append(Paragraph(txt, style))

    def frame(c, doc):
        c.saveState()
        c.setFillColor(HexColor(navy))
        c.setFont("Helvetica-Bold", 9)
        c.drawString(49, 801, "CWP     /     HISTORICAL ARCHIVE")
        c.drawRightString(546, 801, stamp)
        c.setStrokeColor(HexColor(red))
        c.line(49, 791, 546, 791)
        c.line(49, 45, 546, 45)
        c.setFont("Helvetica", 9)
        c.drawString(49, 29, f"{title}    /    {span}")
        c.drawRightString(546, 29, f"{doc.page:02}")
        c.restoreState()

    para(escape(title), "Times-Bold" if news else "Times-Roman", 36 if news else 31)
    para(
        span.upper() + "     /     " + ("INTERNATIONAL EDITION" if news else "SEMIANNUAL REVIEW"),
        "Helvetica-Bold",
        10,
        red,
        16,
    )
    stories = []
    for i, (heading, lines) in enumerate(sections.items()):
        if heading == "Chronological developments" and refs:
            story.append(PageBreak())
        start = len(story)
        story.append(Spacer(1, 5))
        para(escape(heading), "Times-Bold", 20 if news else 16, navy if news else red, 5, True)
        md.append("## " + escape(heading))
        if not lines:
            message = (
                EMPTY
                if not refs and not i and scope not in {"world", "newspaper"}
                else "No eligible developments recorded."
            )
            para(message, "Times-Italic", 11)
            md.append(message)
        for line in lines:
            n = refs.index(line["ref"]) + 1
            txt = escape(line["text"])
            para(
                f'{txt} <link href="#ref{n}" color="{red}"><b>[{n}]</b></link>',
                "Times-Roman",
                11 if heading == "Chronology" else 12,
                after=2 if heading == "Chronology" else 7,
            )
            md.append(f"{re.sub(r'([\\[\]()!])', r'\\\1', txt)} [[{n}]](#ref{n})")
        if news:
            stories.append(story[start:])
            del story[start:]
    if stories:
        if len(stories) % 2:
            stories.append([])
        table = Table(
            [stories[i : i + 2] for i in range(0, len(stories), 2)],
            colWidths=[248, 248],
            splitInRow=1,
        )
        table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEABOVE", (0, 0), (-1, -1), 0.6, HexColor(navy)),
                    ("LINEAFTER", (0, 0), (0, -1), 0.4, HexColor(navy)),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                ]
            )
        )
        story.append(table)
    if refs:
        story.append(PageBreak() if news or scope == "world" else Spacer(1, 20))
        para("Source bibliography", "Times-Roman", 26, keep=True)
        para(
            "SIMULATED PUBLIC RECORDS    /    STRUCTURAL CITATIONS ONLY",
            "Helvetica-Bold",
            9,
            red,
            16,
        )
        md.append("## Source bibliography")
        for n, ref in enumerate(refs, 1):
            src, rev = sources[ref]
            fact = rev.payload["fact"]
            label = f"[{n}]  {fact['key']}   /   {src.platform} · {src.external} v{rev.version}   /   {src.author}"
            para(f'<a name="ref{n}"/>' + escape(label), "Helvetica-Bold", 9, red, 3, True)
            para(escape(fact["statement"]), "Times-Roman", 11, navy, 3, True)
            detail = f"{src.published}   /   {ref}"
            para(detail, "Helvetica", 8, navy, 12)
            md.extend([f'<a id="ref{n}"></a>  ' + escape(label), escape(fact["statement"]), detail])
    SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=43,
        rightMargin=43,
        topMargin=58,
        bottomMargin=53,
        title=title,
        author="CWP fictional demo",
    ).build(story, onFirstPage=frame, onLaterPages=frame)
    path.with_suffix(".md").write_text("\n\n".join(md) + "\n", encoding="utf8")
    return path
