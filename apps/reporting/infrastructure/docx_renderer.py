"""Document structuré ⟶ Word modifiable (.docx) : titres, sommaire (champ Word), tableaux, images, pied de page paramétrable, cachets."""
import io
import re

from docx import Document as DocxDocument
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from apps.reporting.domain.document import Bullets, Callout, Document, Heading, Image, KeyValues, PageBreak, Paragraph, Stamps, Table

CALLOUT_FILL = {'info': 'E7F2F7', 'warn': 'FDF3E0', 'bad': 'FCEAEC', 'ok': 'E8F5EE'}
PAGE_W_CM = 17.0


def _rgb(hexs: str) -> RGBColor:
    return RGBColor.from_string(hexs.upper())


def _shade(cell, fill: str):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear'); shd.set(qn('w:color'), 'auto'); shd.set(qn('w:fill'), fill)
    tcPr.append(shd)


def _field(paragraph, instr: str, placeholder: str = '1'):
    """Champ Word (PAGE, NUMPAGES, TOC…) : la valeur s'actualise à l'ouverture."""
    run = paragraph.add_run()
    for kind, text in (('begin', None), (None, instr), ('separate', None), ('text', placeholder), ('end', None)):
        if kind in ('begin', 'separate', 'end'):
            el = OxmlElement('w:fldChar'); el.set(qn('w:fldCharType'), kind); run._r.append(el)
        elif kind is None:
            el = OxmlElement('w:instrText'); el.set(qn('xml:space'), 'preserve'); el.text = f' {text} '; run._r.append(el)
        else:
            t = OxmlElement('w:t'); t.text = text; run._r.append(t)
    return run


def _footer(section, template: str, variables: dict, color: str):
    section.footer.is_linked_to_previous = False
    p = section.footer.paragraphs[0] if section.footer.paragraphs else section.footer.add_paragraph()
    for r in list(p.runs):
        r._r.getparent().remove(r._r)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for part in re.split(r'(\{page\}|\{pages\})', template.format_map({**{k: v for k, v in variables.items()}, 'page': '{page}', 'pages': '{pages}'}) if template else ''):
        if part == '{page}':
            r = _field(p, 'PAGE')
        elif part == '{pages}':
            r = _field(p, 'NUMPAGES')
        elif part:
            r = p.add_run(part)
        else:
            continue
        r.font.size = Pt(8); r.font.color.rgb = _rgb(color)


def render_docx(doc: Document) -> bytes:
    c = doc.colors
    d = DocxDocument(doc.base_docx_path) if doc.base_docx_path else DocxDocument()
    base = bool(doc.base_docx_path)
    if base:   # modèle Word du cabinet : on garde styles, en-têtes et pieds de page, on remplace le corps
        body = d.element.body
        for child in list(body):
            if child.tag != qn('w:sectPr'):
                body.remove(child)
    sec = d.sections[0]
    if not base:
        sec.page_width, sec.page_height = Cm(21), Cm(29.7)
        sec.left_margin = sec.right_margin = Cm(2); sec.top_margin, sec.bottom_margin = Cm(2.2), Cm(2.2)
        st = d.styles['Normal']; st.font.name = 'Calibri'; st.font.size = Pt(10.5)
        st.element.rPr.rFonts.set(qn('w:eastAsia'), 'Calibri')
        for name, size in (('Heading 1', 17), ('Heading 2', 13), ('Heading 3', 11.5)):
            h = d.styles[name]; h.font.name = 'Calibri'; h.font.size = Pt(size); h.font.bold = True; h.font.color.rgb = _rgb(c['teal'] if name != 'Heading 1' else c['navy'])
    # en-tête : marque + mention de brouillon
    hp = sec.header.paragraphs[0] if sec.header.paragraphs else sec.header.add_paragraph()
    if not hp.text.strip():
        r = hp.add_run(doc.brand); r.font.size = Pt(8.5); r.font.bold = True; r.font.color.rgb = _rgb(c['teal'])
        if doc.watermark:
            r2 = hp.add_run(f'      {doc.watermark} — non validé'); r2.font.size = Pt(8.5); r2.font.bold = True; r2.font.color.rgb = _rgb(c['bad'])
    if not any(p.text.strip() for p in sec.footer.paragraphs):
        _footer(sec, doc.footer or '{reference} — Page {page}/{pages}', doc.footer_vars, '6B7782')

    # ── couverture
    for _ in range(3):
        d.add_paragraph()
    p = d.add_paragraph(); r = p.add_run(doc.brand.upper()); r.font.size = Pt(11); r.font.bold = True; r.font.color.rgb = _rgb(c['amber'])
    p = d.add_paragraph(); r = p.add_run(doc.title); r.font.size = Pt(30); r.font.bold = True; r.font.color.rgb = _rgb(c['navy'])
    p = d.add_paragraph(); r = p.add_run(doc.subtitle); r.font.size = Pt(18); r.font.color.rgb = _rgb(c['teal'])
    d.add_paragraph()
    if doc.cover:
        t = d.add_table(rows=0, cols=2)
        for k, v in doc.cover:
            row = t.add_row().cells
            row[0].text, row[1].text = '', ''
            a = row[0].paragraphs[0].add_run(k); a.bold = True; a.font.color.rgb = _rgb(c['teal'])
            row[1].paragraphs[0].add_run(v)
            row[0].width, row[1].width = Cm(4.2), Cm(12.8)
    d.add_page_break()
    # ── sommaire (champ Word, actualisé à l'ouverture)
    if doc.toc:
        p = d.add_paragraph(); r = p.add_run('Sommaire'); r.font.size = Pt(17); r.font.bold = True; r.font.color.rgb = _rgb(c['navy'])
        toc = d.add_paragraph()
        _field(toc, 'TOC \\o "1-2" \\h \\z \\u', 'Clic droit › Mettre à jour le champ pour afficher le sommaire.')
        settings = d.settings.element
        upd = OxmlElement('w:updateFields'); upd.set(qn('w:val'), 'true'); settings.append(upd)
        d.add_page_break()

    def table(b: Table):
        n = len(b.header)
        t = d.add_table(rows=1, cols=n)
        t.style = 'Table Grid'; t.alignment = WD_TABLE_ALIGNMENT.CENTER
        w = b.widths or [1] * n
        widths = [PAGE_W_CM * x / sum(w) for x in w]
        for i, h in enumerate(b.header):
            cell = t.rows[0].cells[i]; cell.text = ''
            run = cell.paragraphs[0].add_run(h); run.bold = True; run.font.size = Pt(9); run.font.color.rgb = RGBColor(255, 255, 255)
            _shade(cell, c['navy']); cell.width = Cm(widths[i])
            if i in b.right:
                cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        trPr = t.rows[0]._tr.get_or_add_trPr(); hdr = OxmlElement('w:tblHeader'); hdr.set(qn('w:val'), 'true'); trPr.append(hdr)   # répété sur chaque page
        for ri, row in enumerate(b.rows):
            cells = t.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = ''
                run = cells[i].paragraphs[0].add_run(str(v)); run.font.size = Pt(9)
                cells[i].width = Cm(widths[i])
                if i in b.right:
                    cells[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
                if ri % 2:
                    _shade(cells[i], 'F3F6F8')
        d.add_paragraph()

    for blk in doc.blocks:
        if isinstance(blk, Heading):
            d.add_heading(blk.text, level=min(blk.level, 3))
        elif isinstance(blk, Paragraph):
            p = d.add_paragraph(); r = p.add_run(blk.text); r.bold = blk.bold
            if blk.style == 'muted':
                r.italic = True; r.font.color.rgb = _rgb('6B7782')
            elif blk.style == 'small':
                r.font.size = Pt(8.5); r.font.color.rgb = _rgb('4B545E')
        elif isinstance(blk, Bullets):
            for it in blk.items:
                d.add_paragraph(it, style='List Bullet')
        elif isinstance(blk, Table):
            table(blk)
        elif isinstance(blk, KeyValues):
            t = d.add_table(rows=0, cols=2)
            for k, v in blk.items:
                row = t.add_row().cells
                row[0].text, row[1].text = '', ''
                a = row[0].paragraphs[0].add_run(k); a.bold = True; a.font.size = Pt(9.5)
                row[1].paragraphs[0].add_run(str(v)).font.size = Pt(9.5)
                row[0].width, row[1].width = Cm(5), Cm(12)
            d.add_paragraph()
        elif isinstance(blk, Callout):
            t = d.add_table(rows=1, cols=1); t.style = 'Table Grid'
            cell = t.rows[0].cells[0]; _shade(cell, CALLOUT_FILL.get(blk.kind, 'E7F2F7')); cell.text = ''
            a = cell.paragraphs[0].add_run(blk.title); a.bold = True; a.font.color.rgb = _rgb(c.get(blk.kind, c['info']))
            if blk.text:
                cell.add_paragraph(blk.text)
            d.add_paragraph()
        elif isinstance(blk, Image):
            p = d.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(io.BytesIO(blk.data), width=Cm(min(blk.width_cm, PAGE_W_CM)))
            if blk.caption:
                cp = d.add_paragraph(); cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cr = cp.add_run(blk.caption); cr.italic = True; cr.font.size = Pt(8.5); cr.font.color.rgb = _rgb('4B545E')
        elif isinstance(blk, PageBreak):
            d.add_page_break()
        elif isinstance(blk, Stamps):
            if doc.stamps:
                t = d.add_table(rows=1, cols=len(doc.stamps))
                for i, (label, data) in enumerate(doc.stamps):
                    cell = t.rows[0].cells[i]; cell.text = ''
                    cell.paragraphs[0].add_run().add_picture(io.BytesIO(data), width=Cm(4))
                    cap = cell.add_paragraph(); cr = cap.add_run(label); cr.font.size = Pt(8.5); cr.italic = True
                d.add_paragraph()
    d.core_properties.title = f'{doc.title} — {doc.subtitle}'
    d.core_properties.author = doc.brand
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()
