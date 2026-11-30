"""Spécification des feuilles importables (pure, sans Django).

Le classeur de référence n'étant pas encore fourni, les colonnes sont reconnues par *alias* d'en-têtes
(insensibles à la casse et aux accents). Ajuster ALIASES suffit à s'adapter au fichier réel.
"""
import re
import unicodedata
from dataclasses import dataclass, field


def normalize(text) -> str:
    raw = str(text or '').replace('’', ' ').replace("'", ' ').replace('`', ' ')  # apostrophes = séparateurs (« d’activité » → « d activite »)
    s = unicodedata.normalize('NFKD', raw).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()


@dataclass(frozen=True)
class SheetSpec:
    kind: str
    sheet_name: str                      # nom canonique (affiché dans les erreurs)
    sheet_aliases: tuple[str, ...]
    aliases: dict[str, tuple[str, ...]]  # champ applicatif -> en-têtes acceptés
    required: tuple[str, ...]
    ignorable_for_blank: tuple[str, ...] = ()  # champs « d'emplacement » : une ligne qui n'a que ceux-là est vierge
    key_field: str = 'code'


CATALOGUE = SheetSpec(
    kind='CATALOGUE', sheet_name='Checklist', sheet_aliases=('checklist', 'questions', 'catalogue'),
    aliases={
        'code': ('code', 'id', 'ref', 'reference', 'n', 'no', 'numero', 'n°'),
        'theme': ('theme', 'categorie', 'domaine', 'rubrique', 'chapitre'),
        'module': ('module', 'modules', 'module d activite', 'activite', 'type activite', 'activite concernee'),
        'label': ('question', 'libelle', 'controle', 'point de controle', 'intitule', 'designation'),
        'guidance': ('consigne', 'consignes', 'guide', 'instruction', 'instructions', 'aide'),
        'expected_checks': ('verification attendue', 'verifications attendues', 'verification', 'preuve attendue', 'elements a verifier'),
        'modes': ('mode', 'mode de verification', 'modes de verification'),
        'required': ('obligatoire',),
    },
    required=('code', 'theme', 'label'), ignorable_for_blank=('code', 'theme', 'module'), key_field='code',
)

SITES = SheetSpec(
    kind='SITES', sheet_name='Sites', sheet_aliases=('sites', 'etablissements'),
    aliases={
        'code': ('code', 'id', 'code site', 'identifiant', 'n'),
        'name': ('site', 'nom', 'nom du site', 'etablissement', 'designation'),
        'address': ('adresse',),
        'city': ('ville', 'localite', 'commune'),
        'activity': ('activite',),
        'company': ('societe', 'societe exploitante', 'exploitant', 'entreprise'),
    },
    required=('name',), ignorable_for_blank=('code',), key_field='code',
)

SPECS = {s.kind: s for s in (CATALOGUE, SITES)}


def match_headers(header_cells: list, spec: SheetSpec) -> dict[str, int]:
    """Associe chaque champ à l'index de sa colonne (première correspondance)."""
    norm = [normalize(c) for c in header_cells]
    found: dict[str, int] = {}
    for fld, names in spec.aliases.items():
        for i, h in enumerate(norm):
            if h and h in names and i not in found.values():
                found[fld] = i
                break
    return found


def find_header_row(rows: list[list], spec: SheetSpec, scan: int = 15) -> tuple[int, dict[str, int]] | None:
    """Les premières lignes d'un classeur contiennent souvent un titre : on cherche la ligne d'en-têtes."""
    for idx, row in enumerate(rows[:scan]):
        mapping = match_headers(row, spec)
        if all(r in mapping for r in spec.required):
            return idx, mapping
    return None


def cell_text(v) -> str:
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def is_comment_row(values: dict[str, str], spec: SheetSpec) -> bool:
    """Ligne de commentaire / exemple du modèle : clé commençant par « # »."""
    return values.get(spec.key_field, '').startswith('#')


def is_blank_row(values: dict[str, str], spec: SheetSpec) -> bool:
    """Ligne vierge préallouée : aucun contenu hors champs d'emplacement (ex. code déjà numéroté)."""
    return not any(v for k, v in values.items() if k not in spec.ignorable_for_blank)


MODE_KEYWORDS = (('MAINTENANCE_DECLARATION', ('entretien', 'declar')), ('DOCUMENTED_TEST', ('essai', 'test', 'mesure')),
                 ('DIRECT_OBSERVATION', ('observ', 'visuel', 'constat')))


def parse_modes(text: str) -> tuple[list[str], list[str]]:
    """Retourne (modes reconnus, fragments non reconnus)."""
    modes, unknown = [], []
    for part in re.split(r'[;,/\n|]+', text or ''):
        n = normalize(part)
        if not n:
            continue
        hit = next((code for code, kws in MODE_KEYWORDS if any(k in n for k in kws)), None)
        if hit:
            if hit not in modes:
                modes.append(hit)
        else:
            unknown.append(part.strip())
    return modes, unknown


def slug_code(label: str) -> str:
    return re.sub(r'[^A-Z0-9]+', '-', normalize(label).upper()).strip('-')[:40] or 'GEN'


def is_common_module(text: str) -> bool:
    return normalize(text) in ('', 'commun', 'commune', 'communes', 'tous', 'toutes', 'general', 'generale', 'transverse')


def truthy(text: str, default: bool = True) -> bool:
    n = normalize(text)
    if not n:
        return default
    return n in ('oui', 'o', 'yes', 'y', '1', 'true', 'x')
