"""Modèle de classeur RISE'ING : le gabarit que tous les contributeurs doivent respecter.

Les en-têtes sont exactement ceux que reconnaît l'importeur (voir domain/spec.py) ; un test garantit
qu'un modèle rempli est importé sans erreur. Les lignes d'exemple commencent par « # » et sont ignorées.
"""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

TEMPLATE_VERSION = '1.0'
NAVY, TEAL, GREY = '0F2A35', '1D6079', '6B7782'
THIN = Side(style='thin', color='D0D7DE')

CHECKLIST_COLUMNS = [  # (en-tête, largeur, obligatoire, aide)
    ('Code', 14, True, 'Identifiant unique du contrôle (ex. INC-01). Ne jamais le réutiliser ni le modifier une fois publié.'),
    ('Thème', 22, True, 'Thème de rattachement (ex. Incendie). Créé automatiquement s’il n’existe pas.'),
    ('Module d’activité', 22, False, 'Laisser vide pour une question commune à tous les sites ; sinon nom du module (ex. Chaîne du froid).'),
    ('Question', 60, True, 'Libellé du contrôle, formulé comme une question fermée.'),
    ('Consigne', 45, False, 'Instruction affichée à l’ingénieur pendant la visite.'),
    ('Vérification attendue', 40, False, 'Ce que l’ingénieur doit constater ou demander (preuve, document, mesure).'),
    ('Mode de vérification', 34, False, 'Un ou plusieurs : Déclaration d’entretien ; Observation directe ; Essai documenté (séparés par « ; »).'),
    ('Obligatoire', 14, False, 'Oui (par défaut) ou Non.'),
]
CHECKLIST_EXAMPLES = [
    ['#EXEMPLE-01', 'Incendie', '', 'Un système de détection incendie est-il installé et opérationnel ?', 'Vérifier la centrale et les détecteurs par zone.',
     'Plan de maintenance, dernier rapport de vérification', 'Observation directe ; Essai documenté', 'Oui'],
    ['#EXEMPLE-02', 'Organisation', 'Chaîne du froid', 'Les températures des chambres froides sont-elles enregistrées ?', '', 'Relevés des 3 derniers mois', 'Essai documenté', 'Oui'],
]
SITES_COLUMNS = [
    ('Code site', 16, False, 'Code propre au classeur (sert à rejouer l’import sans doublon). Si vide : nom + ville.'),
    ('Nom du site', 34, True, 'Nom de l’établissement. Deux établissements peuvent porter le même nom.'),
    ('Adresse', 40, False, ''),
    ('Ville', 20, False, ''),
    ('Activité', 30, False, 'Activité principale du site.'),
    ('Société exploitante', 30, False, 'Raison sociale de l’exploitant (créée si absente).'),
]
SITES_EXAMPLES = [['#EXEMPLE-S1', 'Usine de transformation', 'Zone industrielle, lot 12', 'Abidjan', 'Agro-industrie', 'Société exemple SA']]

README = [
    ('Modèle de classeur RISE’ING Consulting', 'title'),
    (f'Version du modèle : {TEMPLATE_VERSION}', 'muted'),
    ('', None),
    ('Règles à respecter (obligatoires)', 'h2'),
    ('1. Ne renommez pas les feuilles « Checklist » et « Sites ». Vous pouvez ajouter d’autres feuilles : elles sont ignorées.', None),
    ('2. Ne modifiez ni ne supprimez les en-têtes de colonnes (la 1re ligne). Les colonnes marquées d’un * sont obligatoires.', None),
    ('3. Une ligne = un contrôle (Checklist) ou un établissement (Sites). Pas de cellules fusionnées, pas de lignes de titre dans les données.', None),
    ('4. Le « Code » est unique dans la feuille. Un code en doublon est refusé avec la ligne et le champ concernés.', None),
    ('5. Les lignes vierges préallouées (par exemple un code déjà numéroté sans libellé) restent des emplacements vides : elles ne sont pas importées.', None),
    ('6. Les lignes dont le code commence par « # » sont des exemples ou des commentaires : elles sont ignorées. Supprimez-les ou laissez-les.', None),
    ('7. Modes de vérification admis : Déclaration d’entretien · Observation directe · Essai documenté. Plusieurs valeurs : séparez-les par « ; ».', None),
    ('8. Importer deux fois le même fichier ne crée aucun doublon ; une ligne modifiée est mise à jour.', None),
    ('', None),
    ('Procédure', 'h2'),
    ('Application › Catalogue › Import du classeur › choisir le fichier › vérifier l’aperçu › corriger les erreurs signalées › appliquer.', None),
    ('Le catalogue importé arrive dans un brouillon ; il est ensuite relu puis publié par l’administrateur.', None),
]


def _style_header(ws, columns):
    for i, (name, width, required, help_text) in enumerate(columns, start=1):
        c = ws.cell(row=1, column=i, value=f'{name} *' if required else name)
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor=TEAL if required else NAVY)
        c.alignment = Alignment(vertical='center', wrap_text=True)
        c.border = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
        ws.column_dimensions[get_column_letter(i)].width = width
        if help_text:
            from openpyxl.comments import Comment
            c.comment = Comment(help_text, 'RISE’ING')
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = 'A2'


def _examples(ws, rows):
    for r, values in enumerate(rows, start=2):
        for c, v in enumerate(values, start=1):
            cell = ws.cell(row=r, column=c, value=v or None)
            cell.font = Font(italic=True, color=GREY)
            cell.alignment = Alignment(vertical='top', wrap_text=True)


def build_template(kind: str = 'ALL', themes=(), modules=()) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = 'LISEZ-MOI'
    ws.column_dimensions['A'].width = 130
    for i, (text, style) in enumerate(README, start=1):
        c = ws.cell(row=i, column=1, value=text)
        c.alignment = Alignment(wrap_text=True, vertical='top')
        if style == 'title':
            c.font = Font(bold=True, size=16, color=NAVY)
        elif style == 'h2':
            c.font = Font(bold=True, size=12, color=TEAL)
        elif style == 'muted':
            c.font = Font(italic=True, color=GREY)
    if kind in ('ALL', 'CATALOGUE'):
        ck = wb.create_sheet('Checklist')
        _style_header(ck, CHECKLIST_COLUMNS)
        _examples(ck, CHECKLIST_EXAMPLES)
        dv = DataValidation(type='list', formula1='"Oui,Non"', allow_blank=True, showErrorMessage=True, errorTitle='Valeur invalide', error='Choisissez Oui ou Non.')
        ck.add_data_validation(dv)
        dv.add('H2:H5000')
    if kind in ('ALL', 'SITES'):
        st = wb.create_sheet('Sites')
        _style_header(st, SITES_COLUMNS)
        _examples(st, SITES_EXAMPLES)
    ref = wb.create_sheet('Listes')
    ref.column_dimensions['A'].width = 38
    ref.column_dimensions['B'].width = 38
    ref.column_dimensions['C'].width = 38
    for col, title in enumerate(('Thèmes existants', 'Modules existants', 'Modes de vérification'), start=1):
        c = ref.cell(row=1, column=col, value=title)
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor=NAVY)
    for r, t in enumerate(themes, start=2):
        ref.cell(row=r, column=1, value=t)
    for r, m in enumerate(modules, start=2):
        ref.cell(row=r, column=2, value=m)
    for r, m in enumerate(('Déclaration d’entretien', 'Observation directe', 'Essai documenté'), start=2):
        ref.cell(row=r, column=3, value=m)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
