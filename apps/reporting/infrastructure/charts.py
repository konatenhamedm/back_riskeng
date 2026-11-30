"""Graphiques en couleurs, avec libellés ET valeurs (CdC §3), dessinés avec Pillow : aucune dépendance graphique supplémentaire."""
import io

from PIL import Image, ImageDraw, ImageFont

PALETTE = {'ok': '#1E8E5A', 'warn': '#E08A00', 'bad': '#C9374A', 'info': '#2C7DA0', 'neutral': '#8C96A0', 'brand': '#1D6079', 'P1': '#D92D20', 'P2': '#F08C00', 'P3': '#E5B800', 'P4': '#2E7BD6'}


def _font(size: int, bold: bool = False):
    """Police Vera (livrée avec reportlab) : couvre les accents français, contrairement à la police bitmap par défaut de Pillow."""
    import os

    import reportlab
    path = os.path.join(os.path.dirname(reportlab.__file__), 'fonts', 'VeraBd.ttf' if bold else 'Vera.ttf')
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def bar_chart(items: list[tuple[str, float, str]], title: str = '', unit: str = '', width: int = 1150, formatter=None) -> bytes | None:
    """items = [(libellé, valeur, couleur)]. Barres horizontales ; chaque barre porte son libellé et sa valeur."""
    items = [(l, float(v or 0), c) for l, v, c in items]
    if not items or all(v == 0 for _, v, _ in items):
        return None
    fmt = formatter or (lambda v: f'{v:,.0f}'.replace(',', ' '))
    row_h, top, left, right = 52, 66 if title else 20, 400, 230
    height = top + row_h * len(items) + 20
    img = Image.new('RGB', (width, height), 'white')
    d = ImageDraw.Draw(img)
    f_l, f_v, f_t = _font(25), _font(25, True), _font(29, True)
    if title:
        d.text((20, 16), title, fill='#0F2A35', font=f_t)
    vmax = max(abs(v) for _, v, _ in items) or 1
    avail = width - left - right
    for i, (label, v, color) in enumerate(items):
        y = top + i * row_h
        lab = label if len(label) <= 28 else label[:27] + '…'
        d.text((20, y + 9), lab, fill='#222831', font=f_l)
        w = max(2, int(avail * abs(v) / vmax))
        d.rounded_rectangle((left, y + 5, left + w, y + row_h - 9), radius=4, fill=PALETTE.get(color, color))
        d.text((left + w + 10, y + 9), f'{fmt(v)}{(" " + unit) if unit else ""}', fill='#0F2A35', font=f_v)
    out = io.BytesIO()
    img.save(out, 'PNG', optimize=True)
    return out.getvalue()
