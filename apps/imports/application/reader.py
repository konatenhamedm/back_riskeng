"""Lecture d'un classeur .xlsx (openpyxl, lecture seule, sans macros ni formules évaluées)."""
from dataclasses import dataclass, field

from openpyxl import load_workbook

from apps.common.exceptions import DomainError
from apps.imports.domain import spec as sp


@dataclass
class ParsedRow:
    row: int
    values: dict[str, str]


@dataclass
class ParsedSheet:
    sheet: str
    rows: list[ParsedRow] = field(default_factory=list)
    blank_ignored: int = 0
    problems: list[tuple[int | None, str, str]] = field(default_factory=list)  # (ligne, champ, message)


def read_sheet(path, spec: sp.SheetSpec) -> ParsedSheet:
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception:
        raise DomainError("Fichier illisible : un classeur Excel .xlsx valide est attendu.", 'invalid_workbook', status_code=400)
    try:
        by_name = {sp.normalize(ws.title): ws for ws in wb.worksheets}
        ws = next((by_name[a] for a in spec.sheet_aliases if a in by_name), None)
        out = ParsedSheet(sheet=spec.sheet_name)
        if ws is None:
            out.problems.append((None, '', f"Feuille « {spec.sheet_name} » introuvable (feuilles présentes : {', '.join(w.title for w in wb.worksheets)})."))
            return out
        out.sheet = ws.title
        raw = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    header = sp.find_header_row(raw, spec)
    if header is None:
        need = ', '.join(spec.required)
        out.problems.append((None, '', f"Ligne d'en-têtes introuvable : colonnes obligatoires attendues ({need})."))
        return out
    idx, mapping = header
    for n, row in enumerate(raw[idx + 1:], start=idx + 2):  # numéro de ligne Excel (1-indexé)
        values = {f: sp.cell_text(row[c]) if c < len(row) else '' for f, c in mapping.items()}
        if not any(sp.cell_text(c) for c in row):
            out.blank_ignored += 1
        elif sp.is_comment_row(values, spec):
            out.blank_ignored += 1  # exemple du modèle (« #… ») : jamais importé
        elif sp.is_blank_row(values, spec):
            out.blank_ignored += 1  # emplacement préalloué (ex. n° de ligne seul) : reste vide
        else:
            out.rows.append(ParsedRow(n, values))
    return out
