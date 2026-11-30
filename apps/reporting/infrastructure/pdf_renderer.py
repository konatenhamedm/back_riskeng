"""Document structuré ⟶ PDF (reportlab) : couverture, sommaire paginé, tableaux, images, en-tête/pied de page, « Page x/y », cachets."""
import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import BaseDocTemplate, Frame, Image as RLImage, KeepTogether, PageBreak as RLPageBreak, PageTemplate, Paragraph as RLParagraph, Spacer, Table as RLTable, TableStyle
from reportlab.platypus.tableofcontents import TableOfContents

from apps.reporting.domain.document import Bullets, Callout, Document, Heading, Image, KeyValues, PageBreak, Paragraph, Stamps, Table

SUBST = {'−': '-', '→': '>', '≥': '>=', '≤': '<=', '≠': '!=', '✓': 'OK', ' ': ' ', ' ': ' ', '​': '', '‑': '-'}
PAGE_W = A4[0] - 4 * cm
FILL = {'info': '#E7F2F7', 'warn': '#FDF3E0', 'bad': '#FCEAEC', 'ok': '#E8F5EE'}


def clean(text) -> str:
    """Les polices PDF standard ne couvrent que le Latin-1/WinAnsi : on remplace les rares signes hors jeu plutôt que d'afficher des carrés."""
    s = str(text)
    for a, b in SUBST.items():
        s = s.replace(a, b)
    return s.encode('cp1252', errors='replace').decode('cp1252')


def esc(text) -> str:
    return escape(clean(text))


class _Canvas(rl_canvas.Canvas):
    """Pagination « Page x/y » : le total n'est connu qu'à la fin, on rejoue l'en-tête/pied de chaque page."""

    footer_template, footer_vars, brand, watermark, colors_ = '', {}, '', '', {}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._states = []

    def showPage(self):
        self._states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._states)
        for st in self._states:
            self.__dict__.update(st)
            self._decorate(total)
            super().showPage()
        super().save()

    def _decorate(self, total):
        page = self._pageNumber
        c = self.colors_
        if page > 1:
            self.setFont('Helvetica-Bold', 8.5); self.setFillColor(colors.HexColor('#' + c['teal']))
            self.drawString(2 * cm, A4[1] - 1.3 * cm, clean(self.brand))
            if self.watermark:
                self.setFillColor(colors.HexColor('#' + c['bad'])); self.drawRightString(A4[0] - 2 * cm, A4[1] - 1.3 * cm, clean(f'{self.watermark} - non valide'))
            self.setStrokeColor(colors.HexColor('#D0D7DE')); self.line(2 * cm, A4[1] - 1.5 * cm, A4[0] - 2 * cm, A4[1] - 1.5 * cm)
            self.line(2 * cm, 1.6 * cm, A4[0] - 2 * cm, 1.6 * cm)
            self.setFont('Helvetica', 8); self.setFillColor(colors.HexColor('#6B7782'))
            txt = (self.footer_template or '{reference} - Page {page}/{pages}').format_map({**self.footer_vars, 'page': page, 'pages': total})
            self.drawCentredString(A4[0] / 2, 1.1 * cm, clean(txt))
        if self.watermark:
            self.saveState(); self.setFont('Helvetica-Bold', 70); self.setFillColor(colors.Color(0.79, 0.22, 0.29, alpha=0.07))
            self.translate(A4[0] / 2, A4[1] / 2); self.rotate(45); self.drawCentredString(0, 0, clean(self.watermark)); self.restoreState()


class _DocTemplate(BaseDocTemplate):
    def afterFlowable(self, f):
        if isinstance(f, RLParagraph) and f.style.name in ('H1', 'H2'):
            self.notify('TOCEntry', (0 if f.style.name == 'H1' else 1, f.getPlainText(), self.page))


def render_pdf(doc: Document) -> bytes:
    c = doc.colors
    navy, teal = colors.HexColor('#' + c['navy']), colors.HexColor('#' + c['teal'])
    st = {
        'normal': ParagraphStyle('N', fontName='Helvetica', fontSize=9.5, leading=13, spaceAfter=5),
        'muted': ParagraphStyle('M', fontName='Helvetica-Oblique', fontSize=9.5, leading=13, textColor=colors.HexColor('#6B7782'), spaceAfter=5),
        'small': ParagraphStyle('S', fontName='Helvetica', fontSize=8, leading=10.5, textColor=colors.HexColor('#4B545E'), spaceAfter=4),
        'H1': ParagraphStyle('H1', fontName='Helvetica-Bold', fontSize=16, leading=20, textColor=navy, spaceBefore=14, spaceAfter=8, keepWithNext=True),
        'H2': ParagraphStyle('H2', fontName='Helvetica-Bold', fontSize=12, leading=15, textColor=teal, spaceBefore=10, spaceAfter=5, keepWithNext=True),
        'H3': ParagraphStyle('H3', fontName='Helvetica-Bold', fontSize=10.5, leading=13, textColor=teal, spaceBefore=6, spaceAfter=3, keepWithNext=True),
        'cell': ParagraphStyle('C', fontName='Helvetica', fontSize=8, leading=10),
        'cellr': ParagraphStyle('CR', fontName='Helvetica', fontSize=8, leading=10, alignment=TA_RIGHT),
        'head': ParagraphStyle('Hd', fontName='Helvetica-Bold', fontSize=8, leading=10, textColor=colors.white),
        'headr': ParagraphStyle('HdR', fontName='Helvetica-Bold', fontSize=8, leading=10, textColor=colors.white, alignment=TA_RIGHT),
        'cap': ParagraphStyle('Cap', fontName='Helvetica-Oblique', fontSize=8, leading=10, alignment=TA_CENTER, textColor=colors.HexColor('#4B545E'), spaceAfter=8),
        'cover1': ParagraphStyle('Cv1', fontName='Helvetica-Bold', fontSize=11, textColor=colors.HexColor('#' + c['amber']), spaceAfter=10),
        'cover2': ParagraphStyle('Cv2', fontName='Helvetica-Bold', fontSize=28, leading=33, textColor=navy, spaceAfter=8),
        'cover3': ParagraphStyle('Cv3', fontName='Helvetica', fontSize=17, leading=21, textColor=teal, spaceAfter=24),
    }
    story = [Spacer(1, 3 * cm), RLParagraph(esc(doc.brand.upper()), st['cover1']), RLParagraph(esc(doc.title), st['cover2']), RLParagraph(esc(doc.subtitle), st['cover3'])]
    if doc.cover:
        rows = [[RLParagraph(f'<b>{esc(k)}</b>', st['cell']), RLParagraph(esc(v), st['normal'])] for k, v in doc.cover]
        t = RLTable(rows, colWidths=[4.2 * cm, PAGE_W - 4.2 * cm])
        t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#E1E6EA')), ('TEXTCOLOR', (0, 0), (0, -1), teal)]))
        story.append(t)
    story.append(RLPageBreak())
    if doc.toc:
        story.append(RLParagraph('Sommaire', ParagraphStyle('TocTitle', parent=st['H1'])))   # style hors « H1 » : le sommaire ne se liste pas lui-même
        toc = TableOfContents()
        toc.levelStyles = [ParagraphStyle('T1', fontName='Helvetica-Bold', fontSize=10, leading=15, leftIndent=0, spaceBefore=3), ParagraphStyle('T2', fontName='Helvetica', fontSize=9, leading=13, leftIndent=14)]
        story += [toc, RLPageBreak()]

    def table(b: Table):
        n = len(b.header)
        w = b.widths or [1] * n
        widths = [PAGE_W * x / sum(w) for x in w]
        data = [[RLParagraph(esc(h), st['headr' if i in b.right else 'head']) for i, h in enumerate(b.header)]]
        for row in b.rows:
            data.append([RLParagraph(esc(v), st['cellr' if i in b.right else 'cell']) for i, v in enumerate(row)])
        t = RLTable(data, colWidths=widths, repeatRows=1)
        style = [('BACKGROUND', (0, 0), (-1, 0), navy), ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#D0D7DE')),
                 ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]
        style += [('BACKGROUND', (0, i), (-1, i), colors.HexColor('#F3F6F8')) for i in range(2, len(data), 2)]
        t.setStyle(TableStyle(style))
        return [t, Spacer(1, 8)]

    held: list = []   # titre en attente : solidaire du bloc qui le suit (jamais seul en bas de page), sans jamais changer l'ordre

    def emit(flows, small=True, together=False):
        """Ajoute des éléments dans l'ordre. `small` : le titre en attente reste collé au bloc. `together` : le bloc ne se coupe pas (image + légende)."""
        flows = list(flows)
        if held and small:
            story.append(KeepTogether([*held, *flows]))        # à plat : pas de KeepTogether imbriqués (reportlab les gère mal)
        elif together:
            story.extend(held)
            story.append(KeepTogether(flows))
        else:
            story.extend(held)
            story.extend(flows)
        held.clear()

    for blk in doc.blocks:
        if isinstance(blk, Heading):
            story.extend(held)
            held.clear()
            held.append(RLParagraph(esc(blk.text), st[f'H{min(blk.level, 3)}']))
        elif isinstance(blk, Paragraph):
            style = st[blk.style if blk.style in st else 'normal']
            emit([RLParagraph(('<b>%s</b>' if blk.bold else '%s') % esc(blk.text), style)])
        elif isinstance(blk, Bullets):
            emit([RLParagraph('• ' + esc(it), ParagraphStyle('B', parent=st['normal'], leftIndent=12, firstLineIndent=-8)) for it in blk.items], small=len(blk.items) <= 6)
        elif isinstance(blk, Table):
            emit(table(blk), small=len(blk.rows) <= 12)
        elif isinstance(blk, KeyValues):
            t = RLTable([[RLParagraph(f'<b>{esc(k)}</b>', st['cell']), RLParagraph(esc(v), st['cell'])] for k, v in blk.items], colWidths=[5 * cm, PAGE_W - 5 * cm])
            t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LINEBELOW', (0, 0), (-1, -1), 0.3, colors.HexColor('#E1E6EA'))]))
            emit([t, Spacer(1, 8)])
        elif isinstance(blk, Callout):
            col = colors.HexColor('#' + c.get(blk.kind, c['info']))
            body = [RLParagraph(f'<font color="#{c.get(blk.kind, c["info"])}"><b>{esc(blk.title)}</b></font>', st['normal'])] + ([RLParagraph(esc(blk.text), st['normal'])] if blk.text else [])
            t = RLTable([[body]], colWidths=[PAGE_W])
            t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(FILL.get(blk.kind, '#E7F2F7'))), ('LINEBEFORE', (0, 0), (0, -1), 3, col), ('LEFTPADDING', (0, 0), (-1, -1), 8), ('TOPPADDING', (0, 0), (-1, -1), 5)]))
            emit([t, Spacer(1, 8)])
        elif isinstance(blk, Image):
            w, h = ImageReader(io.BytesIO(blk.data)).getSize()
            width = min(blk.width_cm * cm, PAGE_W)
            parts = [RLImage(io.BytesIO(blk.data), width=width, height=width * h / w)]
            if blk.caption:
                parts.append(RLParagraph(esc(blk.caption), st['cap']))
            emit(parts)
        elif isinstance(blk, PageBreak):
            emit([RLPageBreak()], small=False)
        elif isinstance(blk, Stamps):
            if doc.stamps:
                cells = []
                for label, data in doc.stamps:
                    w, h = ImageReader(io.BytesIO(data)).getSize()
                    cells.append([RLImage(io.BytesIO(data), width=4 * cm, height=4 * cm * h / w), RLParagraph(esc(label), st['cap'])])
                emit([RLTable([[cl for cl in cells]], colWidths=[PAGE_W / len(cells)] * len(cells)), Spacer(1, 8)])

    story.extend(held)

    class Canvas(_Canvas):
        footer_template, footer_vars, brand, watermark, colors_ = doc.footer, doc.footer_vars, doc.brand, doc.watermark, doc.colors

    out = io.BytesIO()
    tpl = _DocTemplate(out, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2.2 * cm, bottomMargin=2.2 * cm, title=clean(f'{doc.title} - {doc.subtitle}'), author=clean(doc.brand))
    tpl.addPageTemplates([PageTemplate(id='all', frames=[Frame(tpl.leftMargin, tpl.bottomMargin, tpl.width, tpl.height, id='f')])])
    tpl.multiBuild(story, canvasmaker=Canvas)
    return out.getvalue()
