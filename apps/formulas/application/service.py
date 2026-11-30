"""Accès aux formules : chargement, calcul, enregistrement d'une nouvelle version (avec cas d'essai), formules d'origine."""
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.formulas.domain import engine
from apps.formulas.domain.catalog import CATALOG, CATALOG_BY_CODE
from apps.formulas.infrastructure.models import Formula, FormulaVersion, Parameter

CODE_RE = re.compile(r'^[A-Z][A-Z0-9_]{2,58}$')
PARAM_RE = re.compile(r'^p_[a-z0-9_]{1,37}$')


@dataclass
class Calc:
    """Résultat d'un calcul, avec la formule et la version utilisées (traçabilité)."""

    code: str
    version_no: int
    status: str
    value: Decimal | None
    missing: list[str]
    message: str
    unit: str = ''
    decimals: int = 0
    labels: dict | None = None   # variable -> libellé lisible (pour afficher « À compléter : … »)

    @property
    def ok(self) -> bool:
        return self.status == engine.OK

    @property
    def display(self) -> str | None:
        if self.value is None:
            return None
        return str(self.value.quantize(Decimal(1).scaleb(-self.decimals), rounding=ROUND_HALF_UP))

    def as_dict(self) -> dict:
        return {'value': engine.plain(self.value), 'display': self.display, 'status': self.status, 'missing': self.missing,
                'message': self.message, 'formula': self.code, 'version': self.version_no, 'unit': self.unit,
                'missing_labels': [(self.labels or {}).get(m, m) for m in self.missing]}


class Registry:
    """Instantané des formules courantes et des paramètres : à charger UNE fois par requête."""

    def __init__(self, versions: dict[str, FormulaVersion], params: dict[str, Decimal]):
        self.versions, self.params = versions, params

    @classmethod
    def load(cls) -> 'Registry':
        ensure_builtin()
        latest: dict[str, FormulaVersion] = {}
        for v in FormulaVersion.objects.select_related('formula').order_by('formula__code', 'version_no'):
            latest[v.formula.code] = v          # le dernier numéro l'emporte
        return cls(latest, {p.code: p.value for p in Parameter.objects.all()})

    def compute(self, code: str, values: dict) -> Calc:
        v = self.versions[code]
        names = [x['name'] for x in v.variables]
        required = [x['name'] for x in v.variables if x.get('required', True)]
        merged = {**self.params, **values}
        try:
            r = engine.evaluate(v.expression, merged, validations=v.validations, required=required, allowed=[*names, *self.params])
        except engine.FormulaError as e:
            r = engine.Result(engine.ERROR, None, [], f'Formule invalide : {e.message}')
        labels = {x['name']: x.get('label') or x['name'] for x in v.variables}
        msg = ('À compléter : ' + ', '.join(labels.get(m, m) for m in r.missing)) if r.status == engine.INCOMPLETE else r.message
        return Calc(code, v.version_no, r.status, r.value, r.missing, msg, v.formula.unit, v.formula.decimals, labels)


def ensure_builtin():
    """Crée (si absentes) les formules d'origine en version 1. Idempotent ; ne touche jamais aux modifications des utilisateurs."""
    existing = set(Formula.objects.values_list('code', flat=True))
    for f in CATALOG:
        if f['code'] in existing:
            continue
        formula = Formula.objects.create(code=f['code'], label=f['label'], description=f['description'], category=f['category'], unit=f['unit'],
                                         decimals=f['decimals'], is_builtin=True)
        FormulaVersion.objects.create(formula=formula, version_no=1, expression=f['expression'], variables=f['variables'], validations=f['validations'],
                                      test_cases=f['test_cases'], comment='Formule d’origine (cahier des charges)')


def _clean_variables(variables, builtin: Formula | None, current: FormulaVersion | None) -> list[dict]:
    if builtin is not None and builtin.is_builtin and current is not None:
        # variables fournies par l'application : noms figés ; libellé, unité et caractère obligatoire modifiables
        by_name = {v['name']: v for v in (variables or [])}
        out = []
        for v in current.variables:
            sent = by_name.get(v['name'], {})
            out.append({**v, 'label': sent.get('label', v['label']), 'unit': sent.get('unit', v.get('unit', '')), 'required': bool(sent.get('required', v.get('required', True)))})
        return out
    names, out = set(), []
    for v in variables or []:
        n = (v.get('name') or '').strip().lower()
        if not engine.NAME_RE.match(n) or n.upper() in engine.FUNCTION_ALIASES:
            raise DomainError(f'Nom de variable invalide : « {v.get("name")} » (lettres minuscules, chiffres et _).', 'invalid_variable', status_code=400)
        if n in names:
            raise DomainError(f'Variable en double : {n}.', 'duplicate_variable', status_code=400)
        names.add(n)
        out.append({'name': n, 'label': v.get('label') or n, 'unit': v.get('unit', ''), 'kind': v.get('kind', 'number'), 'required': bool(v.get('required', True))})
    return out


def with_params(cases, params: dict) -> list[dict]:
    """Les paramètres nommés (p_tva…) sont disponibles dans chaque cas d'essai, comme dans un vrai calcul."""
    return [{**c, 'inputs': {**params, **(c.get('inputs') or {})}} for c in cases]


def check_formula(expression, variables, validations, test_cases, params: dict) -> list[dict]:
    """Valide la syntaxe et les variables, rejoue les cas d'essai. Lève DomainError(400/422) en cas de problème."""
    names = [v['name'] for v in variables]
    allowed = [*names, *params]
    try:
        engine.evaluate(expression, {n: 1 for n in allowed}, validations=[], allowed=allowed)  # syntaxe + variables inconnues
        for v in validations:
            engine.parse(v.get('expr', ''))
            engine.variables_of(v['expr'])
        unknown = sorted(set().union(*(engine.variables_of(v['expr']) for v in validations)) - set(allowed)) if validations else []
        if unknown:
            raise engine.FormulaError(f"Variable(s) inconnue(s) dans une condition : {', '.join(unknown)}.", 'unknown_variable')
    except engine.FormulaError as e:
        raise DomainError(e.message, 'invalid_formula', status_code=400, extra={'kind': e.kind})
    required = [v['name'] for v in variables if v.get('required', True)]
    results = engine.run_cases(expression, with_params(test_cases, params), validations=validations, required=required, allowed=allowed)
    failed = [r for r in results if not r['ok']]
    if failed:
        raise DomainError(f'{len(failed)} cas d’essai en échec : corrigez la formule ou les cas d’essai.', 'formula_tests_failed', status_code=422, extra={'results': results})
    return results


class SaveVersionUseCase:
    @transaction.atomic
    def execute(self, formula: Formula, *, expression, variables, validations, test_cases, comment='', actor=None, request=None) -> FormulaVersion:
        current = formula.versions.order_by('-version_no').first()
        variables = _clean_variables(variables, formula, current)
        params = {p.code: p.value for p in Parameter.objects.all()}
        check_formula(expression, variables, validations or [], test_cases or [], params)
        v = FormulaVersion.objects.create(formula=formula, version_no=(current.version_no + 1) if current else 1, expression=expression.strip(), variables=variables,
                                          validations=validations or [], test_cases=test_cases or [], comment=comment, author=actor)
        audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=formula, before={'expression': current.expression if current else None},
                     after={'formula': formula.code, 'version': v.version_no, 'expression': v.expression})
        return v


class CreateCustomFormulaUseCase:
    @transaction.atomic
    def execute(self, *, code, label, description='', unit='', decimals=2, expression, variables, validations=(), test_cases=(), actor=None, request=None) -> Formula:
        if not CODE_RE.match(code):
            raise DomainError('Code invalide : majuscules, chiffres et _ (3 à 59 caractères, commence par une lettre).', 'invalid_code', status_code=400)
        if Formula.objects.filter(code=code).exists():
            raise DomainError('Ce code existe déjà.', 'code_taken', status_code=409)
        formula = Formula.objects.create(code=code, label=label, description=description, category='CUSTOM', unit=unit, decimals=decimals, is_builtin=False)
        cleaned = _clean_variables(variables, None, None)
        params = {p.code: p.value for p in Parameter.objects.all()}
        check_formula(expression, cleaned, list(validations), list(test_cases), params)
        FormulaVersion.objects.create(formula=formula, version_no=1, expression=expression.strip(), variables=cleaned, validations=list(validations),
                                      test_cases=list(test_cases), comment='Création', author=actor)
        audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=formula, after={'created': code, 'expression': expression})
        return formula


class ResetBuiltinUseCase:
    """Restaure la formule d'origine du cahier des charges (nouvelle version : l'historique est conservé)."""

    @transaction.atomic
    def execute(self, formula: Formula, *, actor=None, request=None) -> FormulaVersion:
        spec = CATALOG_BY_CODE.get(formula.code)
        if not formula.is_builtin or not spec:
            raise DomainError("Seules les formules d'origine peuvent être restaurées.", 'not_builtin', status_code=400)
        current = formula.versions.order_by('-version_no').first()
        v = FormulaVersion.objects.create(formula=formula, version_no=current.version_no + 1, expression=spec['expression'], variables=spec['variables'],
                                          validations=spec['validations'], test_cases=spec['test_cases'], comment='Restauration de la formule d’origine', author=actor)
        audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=formula, before={'expression': current.expression}, after={'reset': formula.code})
        return v
