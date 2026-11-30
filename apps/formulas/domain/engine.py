"""Moteur de formules paramétrables (pur, sans Django).

Les formules sont saisies par les utilisateurs : l'évaluation est donc strictement bornée.
- Syntaxe : nombres, variables (a-z, 0-9, _), + - * / puissance entière 0..6, comparaisons, ET/OU/NON, et les fonctions
  SI, MIN, MAX, ABS, ARRONDI, SOMME (alias anglais : IF, ROUND, SUM, AND, OR, NOT). Aucun autre appel, attribut ou texte.
- Écriture française acceptée : « × ÷ − ≥ ≤ ≠ », « = » pour l'égalité, « ; » entre arguments et « , » décimale (si « ; » est présent).
- Calcul en Decimal (jamais en flottant) ; arrondi à l'affichage uniquement, sauf ARRONDI() explicite.
- Entrée requise absente (None) ⇒ « À compléter » (INCOMPLETE). Un zéro saisi est une donnée distincte d'une absence.
- Conditions bloquantes (« débit > 0 ») ⇒ BLOCKED avec leur message ; division par zéro ⇒ ERROR.
"""
import ast
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, DivisionByZero, InvalidOperation, localcontext
from typing import Any, Iterable, Mapping

MAX_LENGTH, MAX_NODES = 600, 250
OK, INCOMPLETE, BLOCKED, ERROR = 'OK', 'INCOMPLETE', 'BLOCKED', 'ERROR'
NAME_RE = re.compile(r'^[a-z_][a-z0-9_]*$')

FUNCTION_ALIASES = {'SI': 'IF', 'IF': 'IF', 'MIN': 'MIN', 'MAX': 'MAX', 'ABS': 'ABS', 'ARRONDI': 'ROUND', 'ROUND': 'ROUND',
                    'SOMME': 'SUM', 'SUM': 'SUM', 'ET': 'AND', 'AND': 'AND', 'OU': 'OR', 'OR': 'OR', 'NON': 'NOT', 'NOT': 'NOT'}
FUNCTIONS_HELP = [
    ('SI(condition; alors; sinon)', 'Choisit une valeur selon une condition.'), ('MIN(a; b; …) / MAX(a; b; …)', 'Plus petite / plus grande valeur.'),
    ('ABS(x)', 'Valeur absolue.'), ('ARRONDI(x; n)', 'Arrondit à n décimales (0 à 8).'), ('SOMME(a; b; …)', 'Somme.'),
    ('ET(a; b) · OU(a; b) · NON(a)', 'Combinaisons de conditions.'),
]


class FormulaError(Exception):
    """Formule invalide (syntaxe, variable inconnue, construction interdite)."""

    def __init__(self, message: str, kind: str = 'syntax'):
        super().__init__(message)
        self.message, self.kind = message, kind


class _MathError(Exception):
    pass


def plain(d: Decimal | None) -> str | None:
    """Écriture décimale sans exposant ni zéros superflus (205000000, -12.1951219512…)."""
    if d is None:
        return None
    n = d.normalize()
    return format(n.quantize(Decimal(1)) if n == n.to_integral_value() else n, 'f')


@dataclass
class Result:
    status: str
    value: Decimal | None = None
    missing: list[str] = field(default_factory=list)
    message: str = ''

    def as_dict(self) -> dict:
        return {'status': self.status, 'value': plain(self.value), 'missing': self.missing, 'message': self.message}


# ───────────────────────── analyse ─────────────────────────

def _preprocess(expr: str) -> str:
    s = (expr or '').replace('\n', ' ').replace('\r', ' ').strip()
    if len(s) > MAX_LENGTH:
        raise FormulaError(f'Formule trop longue (maximum {MAX_LENGTH} caractères).')
    s = s.lstrip('=').strip()                                                      # style tableur « =A*B »
    for a, b in (('×', '*'), ('÷', '/'), ('−', '-'), ('≥', '>='), ('≤', '<='), ('≠', '!='), ('<>', '!='), ('·', '*')):
        s = s.replace(a, b)
    if ';' in s:                                                                   # écriture française : « ; » sépare, « , » est décimale
        s = re.sub(r'(?<=\d),(?=\d)', '.', s).replace(';', ',')
    s = re.sub(r'(?<![<>=!])=(?!=)', '==', s)                                       # « = » seul : égalité
    return s


@dataclass(frozen=True)
class Parsed:
    source: str
    tree: ast.Expression
    names: frozenset[str]


_BIN = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
_CMP = (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)


def parse(expression: str) -> Parsed:
    if not (expression or '').strip():
        raise FormulaError('La formule est vide.')
    src = _preprocess(expression)
    try:
        tree = ast.parse(src, mode='eval')
    except SyntaxError:
        raise FormulaError('Syntaxe invalide : vérifiez les parenthèses, les opérateurs et les séparateurs.')
    names, count = set(), 0
    for node in ast.walk(tree):
        count += 1
        if count > MAX_NODES:
            raise FormulaError('Formule trop complexe.')
        if isinstance(node, (ast.Expression, ast.Load, ast.operator, ast.unaryop, ast.boolop, ast.cmpop)):
            if isinstance(node, ast.operator) and not isinstance(node, _BIN):
                raise FormulaError('Opérateur non autorisé (utilisez + - * / et la puissance entière).', 'forbidden')
            if isinstance(node, ast.cmpop) and not isinstance(node, _CMP):
                raise FormulaError('Comparaison non autorisée.', 'forbidden')
            continue
        if isinstance(node, (ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare)):
            continue
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise FormulaError('Seuls les nombres sont autorisés (pas de texte).', 'forbidden')
            continue
        if isinstance(node, ast.Name):
            if not NAME_RE.match(node.id.lower()) and node.id.upper() not in FUNCTION_ALIASES:
                raise FormulaError(f'Nom invalide : « {node.id} ».', 'forbidden')
            continue
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id.upper() not in FUNCTION_ALIASES or node.keywords:
                raise FormulaError('Fonction non autorisée. Disponibles : SI, MIN, MAX, ABS, ARRONDI, SOMME, ET, OU, NON.', 'forbidden')
            continue
        raise FormulaError('Construction non autorisée dans une formule (attributs, listes, texte, lambda… sont interdits).', 'forbidden')
    call_funcs = {n.func for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n not in call_funcs:
            names.add(n.id.lower())
    return Parsed(src, tree, frozenset(names))


def variables_of(*expressions: str) -> set[str]:
    out: set[str] = set()
    for e in expressions:
        out |= parse(e).names
    return out


# ───────────────────────── évaluation ─────────────────────────

def _num(x) -> Decimal:
    if isinstance(x, bool):
        raise _MathError('Une condition ne peut pas servir de nombre.')
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))


def _eval(node, env: Mapping[str, Decimal], src: str):
    if isinstance(node, ast.Expression):
        return _eval(node.body, env, src)
    if isinstance(node, ast.Constant):
        seg = ast.get_source_segment(src, node) or str(node.value)   # littéral exact : pas de perte de précision flottante
        try:
            return Decimal(seg)
        except InvalidOperation:
            return Decimal(str(node.value))
    if isinstance(node, ast.Name):
        return env[node.id.lower()]
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            v = _eval(node.operand, env, src)
            if not isinstance(v, bool):
                raise _MathError('NON() attend une condition.')
            return not v
        v = _num(_eval(node.operand, env, src))
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp):
        a, b = _num(_eval(node.left, env, src)), _num(_eval(node.right, env, src))
        if isinstance(node.op, ast.Add):
            return a + b
        if isinstance(node.op, ast.Sub):
            return a - b
        if isinstance(node.op, ast.Mult):
            return a * b
        if isinstance(node.op, ast.Div):
            if b == 0:
                raise _MathError('Division par zéro.')
            return a / b
        if b != b.to_integral_value() or not (0 <= b <= 6):
            raise _MathError('La puissance doit être un entier entre 0 et 6.')
        return a ** int(b)
    if isinstance(node, ast.Compare):
        left = _num(_eval(node.left, env, src))
        for op, right_node in zip(node.ops, node.comparators):
            right = _num(_eval(right_node, env, src))
            ok = {ast.Lt: left < right, ast.LtE: left <= right, ast.Gt: left > right, ast.GtE: left >= right, ast.Eq: left == right, ast.NotEq: left != right}[type(op)]
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.BoolOp):
        vals = [_eval(v, env, src) for v in node.values]
        if not all(isinstance(v, bool) for v in vals):
            raise _MathError('ET / OU attendent des conditions.')
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Call):
        fn = FUNCTION_ALIASES[node.func.id.upper()]
        if fn == 'IF':
            if len(node.args) != 3:
                raise _MathError('SI attend 3 arguments : SI(condition; alors; sinon).')
            cond = _eval(node.args[0], env, src)
            if not isinstance(cond, bool):
                raise _MathError('Le premier argument de SI doit être une condition.')
            return _eval(node.args[1] if cond else node.args[2], env, src)
        args = [_eval(a, env, src) for a in node.args]
        if fn in ('AND', 'OR'):
            if not args or not all(isinstance(a, bool) for a in args):
                raise _MathError('ET / OU attendent des conditions.')
            return all(args) if fn == 'AND' else any(args)
        if fn == 'NOT':
            if len(args) != 1 or not isinstance(args[0], bool):
                raise _MathError('NON attend une condition.')
            return not args[0]
        nums = [_num(a) for a in args]
        if fn in ('MIN', 'MAX', 'SUM'):
            if not nums:
                raise _MathError(f'{node.func.id.upper()} attend au moins un argument.')
            return {'MIN': min, 'MAX': max, 'SUM': sum}[fn](nums) if fn != 'SUM' else sum(nums, Decimal(0))
        if fn == 'ABS':
            if len(nums) != 1:
                raise _MathError('ABS attend un argument.')
            return abs(nums[0])
        if fn == 'ROUND':
            if len(nums) not in (1, 2) or (len(nums) == 2 and (nums[1] != nums[1].to_integral_value() or not 0 <= nums[1] <= 8)):
                raise _MathError('ARRONDI(x; n) : n entre 0 et 8.')
            n = int(nums[1]) if len(nums) == 2 else 0
            return nums[0].quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP)
    raise _MathError('Expression non évaluable.')


def _run(parsed: Parsed, env: Mapping[str, Decimal]):
    with localcontext() as ctx:
        ctx.prec = 34
        try:
            return _eval(parsed.tree, env, parsed.source)
        except (DivisionByZero, InvalidOperation, ZeroDivisionError):
            raise _MathError('Division par zéro ou opération impossible.')
        except OverflowError:
            raise _MathError('Résultat trop grand.')


def evaluate(expression: str, values: Mapping[str, Any], *, validations: Iterable[Mapping[str, str]] = (), required: Iterable[str] | None = None,
             allowed: Iterable[str] | None = None) -> Result:
    """Évalue `expression`.
    values   : variable -> nombre ou None (absent).
    required : variables dont l'absence donne « À compléter » ; les autres, si absentes, valent 0. Par défaut : toutes.
    allowed  : si fourni, toute autre variable est une erreur de formule."""
    validations = list(validations)
    main = parse(expression)
    vparsed = [(parse(v['expr']), v.get('message') or 'Condition non satisfaite.') for v in validations if (v.get('expr') or '').strip()]
    names = set(main.names).union(*(p.names for p, _ in vparsed)) if vparsed else set(main.names)
    if allowed is not None:
        unknown = sorted(names - set(allowed))
        if unknown:
            raise FormulaError(f"Variable(s) inconnue(s) : {', '.join(unknown)}.", 'unknown_variable')
    vals = {k.lower(): v for k, v in values.items()}
    req = set(n.lower() for n in required) if required is not None else set(names)
    missing = sorted(n for n in names if n in req and vals.get(n) is None)
    if missing:
        return Result(INCOMPLETE, None, missing, 'À compléter : ' + ', '.join(missing))
    try:
        env = {n: _num(vals[n]) if vals.get(n) is not None else Decimal(0) for n in names}
    except (InvalidOperation, ValueError):
        return Result(ERROR, None, [], 'Valeur non numérique.')
    try:
        for p, message in vparsed:
            ok = _run(p, env)
            if not isinstance(ok, bool):
                return Result(ERROR, None, [], 'Une condition de contrôle doit être une comparaison.')
            if not ok:
                return Result(BLOCKED, None, [], message)
        value = _run(main, env)
    except _MathError as e:
        return Result(ERROR, None, [], str(e))
    if isinstance(value, bool):
        return Result(ERROR, None, [], 'La formule doit produire un nombre, pas une condition.')
    return Result(OK, value)


# ───────────────────────── cas de test ─────────────────────────

def run_cases(expression: str, cases: Iterable[Mapping[str, Any]], *, validations=(), required=None, allowed=None) -> list[dict]:
    """Rejoue des cas d'essai {name, inputs, expected | expected_status}. Le résultat attendu est comparé au nombre de décimales saisi."""
    out = []
    for c in cases:
        res = evaluate(expression, c.get('inputs') or {}, validations=validations, required=required, allowed=allowed)
        exp_status = c.get('expected_status') or (OK if c.get('expected') not in (None, '') else None)
        ok, detail = True, ''
        if exp_status and res.status != exp_status:
            ok, detail = False, f'statut {res.status} au lieu de {exp_status}' + (f' ({res.message})' if res.message else '')
        elif exp_status == OK and c.get('expected') not in (None, ''):
            exp = Decimal(str(c['expected']))
            places = max(0, -exp.as_tuple().exponent)
            got = res.value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP) if res.value is not None else None
            if got != exp:
                ok, detail = False, f'obtenu {res.value} au lieu de {exp}'
        out.append({'name': c.get('name', ''), 'ok': ok, 'status': res.status, 'value': None if res.value is None else str(res.value), 'detail': detail})
    return out
