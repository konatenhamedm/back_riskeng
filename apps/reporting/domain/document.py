"""Modèle de document structuré (pur, sans Django) : le même contenu alimente le Word modifiable et le PDF."""
from dataclasses import dataclass, field


@dataclass
class Heading:
    level: int
    text: str


@dataclass
class Paragraph:
    text: str
    style: str = 'normal'     # normal | muted | small
    bold: bool = False


@dataclass
class Bullets:
    items: list[str]


@dataclass
class Table:
    header: list[str]
    rows: list[list[str]]
    widths: list[float] | None = None     # proportions (somme libre)
    right: set[int] = field(default_factory=set)   # colonnes alignées à droite (montants)
    caption: str = ''


@dataclass
class Image:
    data: bytes
    caption: str = ''
    width_cm: float = 15.0


@dataclass
class KeyValues:
    items: list[tuple[str, str]]


@dataclass
class Callout:
    kind: str                 # info | warn | bad | ok
    title: str
    text: str = ''


@dataclass
class PageBreak:
    pass


@dataclass
class Stamps:
    """Emplacement des cachets (cabinet / nominatif) : rendus depuis `Document.stamps`, jamais sur un brouillon."""


@dataclass
class Document:
    title: str
    subtitle: str = ''
    cover: list[tuple[str, str]] = field(default_factory=list)     # lignes de la page de garde
    blocks: list = field(default_factory=list)
    footer: str = ''                                                # modèle : {reference} {site} {version} {date} {page} {pages}
    footer_vars: dict = field(default_factory=dict)
    watermark: str = ''                                             # ex. « BROUILLON »
    stamps: list[tuple[str, bytes]] = field(default_factory=list)  # (légende, image) insérés à la signature
    brand: str = 'RISE’ING Consulting'
    colors: dict = field(default_factory=lambda: {'navy': '0F2A35', 'teal': '1D6079', 'amber': 'E0A526', 'ok': '1E8E5A', 'warn': 'B87408', 'bad': 'C9374A', 'info': '2C7DA0'})
    base_docx_path: str | None = None
    toc: bool = True
