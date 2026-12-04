"""Modèle Excel des employés (téléchargeable) et import : lecture, contrôle, aperçu, application.

Les en-têtes du modèle sont exactement ceux que reconnaît l'importeur ; une ligne dont le matricule commence par « # »
est un exemple ignoré. Le contrôle est identique à l'aperçu et à l'application : ce qui est annoncé est ce qui est fait.
"""
import re
import unicodedata
from datetime import date, datetime
from io import BytesIO

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from apps.accounts.application import audit
from apps.accounts.infrastructure.models import User
from apps.common.exceptions import DomainError
from apps.directory.infrastructure.models import Site
from apps.hr.infrastructure.models import Employee

TEMPLATE_VERSION = '1.0'
MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024
NAVY, TEAL, GREY = '0F2A35', '1D6079', '6B7782'
THIN = Side(style='thin', color='D0D7DE')
SHEET = 'Employés'
STATUS_IN, STATUS_OUT = 'En poste', 'Parti'

COLUMNS = [  # (clé, en-tête, largeur, obligatoire, aide)
    ('matricule', 'Matricule', 14, True, 'Identifiant unique de l’employé dans l’entreprise (ex. EMP-001). Sert à mettre à jour la fiche si vous réimportez.'),
    ('last_name', 'Nom', 22, True, 'Nom de famille.'),
    ('first_name', 'Prénoms', 22, True, ''),
    ('email', 'E-mail', 32, False, 'Obligatoire pour créer un compte de connexion. L’adresse sert d’identifiant : elle doit être unique.'),
    ('phone', 'Téléphone', 16, False, ''),
    ('job_title', 'Fonction', 24, False, 'Ex. Chef d’atelier, Comptable.'),
    ('department', 'Service', 22, False, 'Ex. Production, Comptabilité.'),
    ('site', 'Établissement', 28, False, 'Nom d’un établissement de l’entreprise (liste déroulante). Vide = siège / non précisé.'),
    ('hire_date', 'Date d’embauche', 16, False, 'Format JJ/MM/AAAA.'),
    ('status', 'Statut', 12, False, f'« {STATUS_IN} » (par défaut) ou « {STATUS_OUT} » (a quitté l’entreprise).'),
]
EXAMPLES = [
    ['#EXEMPLE-1', 'KOUASSI', 'Aya Marie', 'aya.kouassi@entreprise.ci', '0102030405', 'Responsable qualité', 'Qualité', '', '15/03/2021', STATUS_IN],
    ['#EXEMPLE-2', 'TRAORE', 'Ibrahim', '', '', 'Opérateur de production', 'Production', '', '02/09/2023', STATUS_IN],
]
README = [
    ('Modèle d’import des employés — RISKENG', 'title'),
    (f'Version {TEMPLATE_VERSION}', 'muted'),
    ('', None),
    ('Comment faire ?', 'h2'),
    ('1. Renseignez un employé par ligne dans la feuille « Employés ». Les colonnes en bleu foncé (*) sont obligatoires : Matricule, Nom, Prénoms.', None),
    ('2. Ne modifiez pas les titres de colonnes. Vous pouvez supprimer les lignes d’exemple (matricule commençant par #), elles sont de toute façon ignorées.', None),
    ('3. Enregistrez au format .xlsx puis importez le fichier dans RISKENG (menu Employés › Importer). Un aperçu s’affiche avant toute modification.', None),
    ('', None),
    ('À savoir', 'h2'),
    ('• Le matricule identifie l’employé : si vous réimportez un fichier, les fiches existantes sont mises à jour, jamais dupliquées.', None),
    ('• L’e-mail est nécessaire pour créer un compte de connexion. Une même adresse ne peut pas servir à deux personnes.', None),
    ('• Statut « Parti » : la fiche est conservée mais l’employé n’est plus en poste (son compte est désactivé).', None),
    ('• Maximum 5 000 lignes par fichier.', None),
]


def _norm(s) -> str:
    s = unicodedata.normalize('NFKD', str(s or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', ' ', s.lower().replace('*', '')).strip()


HEADERS = {_norm(h): key for key, h, *_ in COLUMNS}


def build_template(site_names=()) -> bytes:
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
    es = wb.create_sheet(SHEET)
    for i, (_, name, width, required, help_text) in enumerate(COLUMNS, start=1):
        c = es.cell(row=1, column=i, value=f'{name} *' if required else name)
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor=TEAL if required else NAVY)
        c.alignment = Alignment(vertical='center', wrap_text=True)
        c.border = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
        es.column_dimensions[get_column_letter(i)].width = width
        if help_text:
            c.comment = Comment(help_text, 'RISKENG')
    es.row_dimensions[1].height = 30
    es.freeze_panes = 'A2'
    for r, values in enumerate(EXAMPLES, start=2):
        for c, v in enumerate(values, start=1):
            cell = es.cell(row=r, column=c, value=v or None)
            cell.font = Font(italic=True, color=GREY)
    keys = [k for k, *_ in COLUMNS]
    letter = lambda key: get_column_letter(keys.index(key) + 1)  # noqa: E731
    st = DataValidation(type='list', formula1=f'"{STATUS_IN},{STATUS_OUT}"', allow_blank=True)
    es.add_data_validation(st)
    st.add(f'{letter("status")}2:{letter("status")}{MAX_ROWS + 1}')
    names = [n for n in site_names if n and ',' not in n]
    if names:
        ls = wb.create_sheet('Établissements')
        ls.cell(row=1, column=1, value='Établissements de l’entreprise').font = Font(bold=True)
        ls.column_dimensions['A'].width = 40
        for i, n in enumerate(names, start=2):
            ls.cell(row=i, column=1, value=n)
        dv = DataValidation(type='list', formula1=f"='Établissements'!$A$2:$A${len(names) + 1}", allow_blank=True)
        es.add_data_validation(dv)
        dv.add(f'{letter("site")}2:{letter("site")}{MAX_ROWS + 1}')
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def _s(v) -> str:
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _parse_date(v):
    if v is None or v == '':
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = str(v).strip()
    for fmt in ('%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y', '%d.%m.%Y'):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    raise ValueError(f'date invalide « {t} » (attendu JJ/MM/AAAA)')


def read_rows(file) -> list[dict]:
    """Lit la feuille « Employés » → [{row, key: valeur…}] sans aucune règle métier. Erreurs de fichier : DomainError."""
    if getattr(file, 'size', 0) > MAX_BYTES:
        raise DomainError('Fichier trop volumineux (5 Mo maximum).', 'file_too_large', status_code=400)
    try:
        wb = load_workbook(file, read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        raise DomainError('Fichier illisible : envoyez un classeur Excel .xlsx.', 'bad_workbook', status_code=400)
    ws = wb[SHEET] if SHEET in wb.sheetnames else None
    if ws is None:
        raise DomainError(f'La feuille « {SHEET} » est introuvable : utilisez le modèle téléchargeable.', 'missing_sheet', status_code=400)
    it = ws.iter_rows(values_only=True)
    header = next(it, None)
    if not header:
        raise DomainError('La feuille est vide.', 'empty_sheet', status_code=400)
    cols = {i: HEADERS[_norm(h)] for i, h in enumerate(header) if _norm(h) in HEADERS}
    missing = [h for key, h, _, req, _h in COLUMNS if req and key not in cols.values()]
    if missing:
        raise DomainError(f"Colonne(s) obligatoire(s) absente(s) : {', '.join(missing)}. Utilisez le modèle sans modifier les titres.", 'missing_columns', status_code=400)
    rows = []
    for n, values in enumerate(it, start=2):
        if n - 1 > MAX_ROWS:
            raise DomainError(f'Plus de {MAX_ROWS} lignes : scindez le fichier.', 'too_many_rows', status_code=400)
        rec = {key: values[i] if i < len(values) else None for i, key in cols.items()}
        if not any(_s(v) for v in rec.values()) or _s(rec.get('matricule')).startswith('#'):
            continue   # ligne vierge ou exemple
        rec['row'] = n
        rows.append(rec)
    return rows


def plan(organization, rows) -> dict:
    """Contrôle chaque ligne et décide : créer / mettre à jour / inchangée / erreur. Aucune écriture."""
    sites = {s.name.strip().lower(): s for s in Site.objects.filter(operating_company=organization)}
    existing = {e.matricule.lower(): e for e in Employee.objects.filter(organization=organization).select_related('site', 'user')}
    users_by_email = {u.email.lower(): u for u in User.objects.all().only('id', 'email')}
    seen_mat, seen_email = {}, {}
    out, errors = [], []

    def err(row, field, msg):
        errors.append({'row': row, 'field': field, 'message': msg})

    for r in rows:
        n, bad = r['row'], False
        mat, last, first = _s(r.get('matricule')), _s(r.get('last_name')), _s(r.get('first_name'))
        email = _s(r.get('email')).lower()
        for field, val, label in (('matricule', mat, 'Matricule'), ('last_name', last, 'Nom'), ('first_name', first, 'Prénoms')):
            if not val:
                err(n, label, 'Valeur obligatoire.'); bad = True
        if mat and mat.lower() in seen_mat:
            err(n, 'Matricule', f'Matricule {mat} en double (déjà ligne {seen_mat[mat.lower()]}).'); bad = True
        elif mat:
            seen_mat[mat.lower()] = n
        if email:
            try:
                validate_email(email)
            except DjangoValidationError:
                err(n, 'E-mail', f'Adresse invalide : {email}'); bad = True
            else:
                if email in seen_email:
                    err(n, 'E-mail', f'Adresse {email} en double (déjà ligne {seen_email[email]}).'); bad = True
                seen_email.setdefault(email, n)
        try:
            hire = _parse_date(r.get('hire_date'))
        except ValueError as e:
            err(n, 'Date d’embauche', str(e)); hire, bad = None, True
        site_name = _s(r.get('site'))
        site = None
        if site_name:
            site = sites.get(site_name.lower())
            if not site:
                err(n, 'Établissement', f'« {site_name} » n’est pas un établissement de cette entreprise.'); bad = True
        status = _s(r.get('status')).lower()
        if status and status not in (STATUS_IN.lower(), STATUS_OUT.lower()):
            err(n, 'Statut', f'« {_s(r.get("status"))} » : choisissez « {STATUS_IN} » ou « {STATUS_OUT} ».'); bad = True
        active = status != STATUS_OUT.lower()
        cur = existing.get(mat.lower()) if mat else None
        warn = None
        if email and not bad:
            owner = users_by_email.get(email)
            if owner and not (cur and cur.user_id == owner.id):
                warn = 'Un compte existe déjà avec cette adresse : aucun nouveau compte ne sera créé pour cette ligne.'
        data = {'matricule': mat, 'last_name': last, 'first_name': first, 'email': email, 'phone': _s(r.get('phone')),
                'job_title': _s(r.get('job_title')), 'department': _s(r.get('department')), 'site': site, 'hire_date': hire, 'is_active': active}
        if bad:
            action = 'error'
        elif not cur:
            action = 'create'
        else:
            if cur.user_id and email != cur.email.lower():
                err(n, 'E-mail', 'Cet employé a déjà un compte : son adresse (identifiant) ne peut pas être modifiée par import.'); action = 'error'
            else:
                changed = any(getattr(cur, k) != v for k, v in data.items())
                action = 'update' if changed else 'unchanged'
        out.append({'row': n, 'action': action, 'warning': warn, 'data': data, 'employee': cur})
    return {'items': out, 'errors': errors}


def summarize(p: dict, create_accounts: bool) -> dict:
    items = p['items']
    count = lambda a: sum(1 for i in items if i['action'] == a)  # noqa: E731
    eligible = [i for i in items if i['action'] in ('create', 'update', 'unchanged') and i['data']['email'] and i['data']['is_active']
                and not (i['employee'] and i['employee'].user_id) and not i['warning']]
    return {
        'rows_read': len(items), 'to_create': count('create'), 'to_update': count('update'), 'unchanged': count('unchanged'), 'errors': count('error'),
        'accounts_eligible': len(eligible), 'without_email': sum(1 for i in items if i['action'] != 'error' and not i['data']['email'] and i['data']['is_active']),
        'create_accounts': create_accounts,
    }


def preview_payload(p: dict, create_accounts: bool) -> dict:
    sample = [{'row': i['row'], 'action': i['action'], 'matricule': i['data']['matricule'], 'name': f"{i['data']['first_name']} {i['data']['last_name']}".strip(),
               'email': i['data']['email'], 'warning': i['warning']} for i in p['items'][:200]]
    return {'stats': summarize(p, create_accounts), 'rows': sample, 'errors': p['errors'][:200], 'error_total': len(p['errors'])}


@transaction.atomic
def apply(organization, p: dict, *, skip_errors: bool, actor, request=None) -> dict:
    """Écrit les lignes valides. Si des erreurs existent et que skip_errors est faux : rien n'est écrit."""
    if p['errors'] and not skip_errors:
        raise DomainError('Le fichier contient des erreurs : corrigez-les ou importez uniquement les lignes valides.', 'import_has_errors', status_code=422)
    created, updated, touched = 0, 0, []
    for i in p['items']:
        if i['action'] == 'create':
            touched.append(Employee.objects.create(organization=organization, **i['data'])); created += 1
        elif i['action'] == 'update':
            emp = i['employee']
            for k, v in i['data'].items():
                setattr(emp, k, v)
            emp.save()
            if emp.user_id:
                emp.user.first_name, emp.user.last_name, emp.user.is_active = emp.first_name, emp.last_name, emp.is_active
                if not emp.is_active:
                    emp.user.session_epoch += 1
                emp.user.save(update_fields=['first_name', 'last_name', 'is_active', 'session_epoch', 'updated_at'])
            touched.append(emp); updated += 1
        elif i['action'] == 'unchanged':
            touched.append(i['employee'])
    audit.record(audit.Action.EMPLOYEE_IMPORT, actor=actor, request=request, object_type='Organization', object_id=str(organization.pk),
                 after={'organization': organization.name, 'created': created, 'updated': updated, 'errors_skipped': sum(1 for i in p['items'] if i['action'] == 'error')})
    return {'created': created, 'updated': updated, 'unchanged': sum(1 for i in p['items'] if i['action'] == 'unchanged'), 'skipped_errors': sum(1 for i in p['items'] if i['action'] == 'error'), 'employees': touched}
