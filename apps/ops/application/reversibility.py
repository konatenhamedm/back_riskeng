"""Export de réversibilité (CdC §6) : données structurées, relations, identifiants stables, pièces originales et rapports publiés.

Format de l'archive (.zip) :
  manifest.json       version du format, date, effectifs par table, empreinte SHA-256 de chaque fichier, versions de formules
  README.txt          description lisible du contenu
  relations.json      carte des relations (clé étrangère / many-to-many) entre tables
  data/<app>.<modèle>.ndjson   une ligne JSON par enregistrement : {"model", "pk", "fields"}  — pk = UUID stable
  files/private/...   pièces originales, rapports publiés (Word, PDF, Word déposés), photos de rapport, modèles, cachets
  files/public/...    médias publics éventuels
Les mots de passe, secrets 2FA et jetons d'invitation ne sont JAMAIS exportés."""
import hashlib
import io
import json
import os
import zipfile
from datetime import datetime, timezone

from django.apps import apps
from django.conf import settings
from django.core import serializers
from django.core.serializers.json import DjangoJSONEncoder

FORMAT_VERSION = '1.0'
INCLUDED_APPS = ['accounts', 'directory', 'missions', 'questionnaires', 'inspections', 'evidence', 'actions', 'valuation', 'business_interruption', 'protection',
                 'reporting', 'imports', 'formulas', 'common']
EXCLUDED_MODELS = {'ops.opsexport', 'common.clientmutation', 'common.counter'}
SECRET_FIELDS = {'accounts.user': {'password', 'mfa_secret'}, 'accounts.invitation': {'token_hash'}}
BATCH = 500

README = """Export de réversibilité — RISE'ING Consulting
==============================================
Cette archive contient l'intégralité des données de l'application, dans des formats ouverts, afin de pouvoir les restituer ou les migrer.

- data/*.ndjson : une ligne JSON par enregistrement ({"model": "app.modèle", "pk": "<UUID>", "fields": {...}}).
  Les clés étrangères sont exprimées par l'identifiant (UUID) de l'objet référencé ; les relations many-to-many par une liste d'identifiants.
  Les identifiants sont stables : ils sont identiques à ceux de l'application.
- relations.json : carte de toutes les relations entre tables.
- files/ : pièces originales (photos, documents), rapports publiés (Word, PDF, Word déposés) et photos de rapport, à leur chemin d'origine.
  Le champ « file » (ou « image », « base_docx ») d'un enregistrement donne le chemin relatif sous files/private/.
- manifest.json : effectifs par table et empreinte SHA-256 de chaque fichier (pour vérifier l'intégrité).
Les mots de passe, secrets d'authentification à deux facteurs et jetons d'invitation ne sont pas exportés.
Les rapports publiés (Report.snapshot) contiennent les données figées au moment de la publication.
"""


def _models():
    out = []
    for m in apps.get_models():
        label = f'{m._meta.app_label}.{m._meta.model_name}'
        if m._meta.app_label in INCLUDED_APPS and label not in EXCLUDED_MODELS:
            out.append(m)
    return sorted(out, key=lambda m: (m._meta.app_label, m._meta.model_name))


def relations_map() -> list[dict]:
    rel = []
    for m in _models():
        for f in m._meta.get_fields():
            if f.is_relation and not f.auto_created and f.related_model is not None:
                rel.append({'model': f'{m._meta.app_label}.{m._meta.model_name}', 'field': f.name, 'type': 'many-to-many' if f.many_to_many else 'foreign-key', 'to': f'{f.related_model._meta.app_label}.{f.related_model._meta.model_name}'})
    return rel


def _clean(record: dict) -> dict:
    secrets = SECRET_FIELDS.get(record['model'], set())
    fields = {k: ('' if k in secrets else v) for k, v in record['fields'].items()}
    return {'model': record['model'], 'pk': str(record['pk']), 'fields': fields}


def _walk(root) -> list[tuple[str, str]]:
    out = []
    root = str(root)
    if not os.path.isdir(root):
        return out
    for dirpath, _, files in os.walk(root):
        for f in sorted(files):
            full = os.path.join(dirpath, f)
            out.append((full, os.path.relpath(full, root)))
    return sorted(out, key=lambda x: x[1])


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def build_export(dest_path: str) -> dict:
    """Écrit l'archive à `dest_path` (fichier .zip) et renvoie le manifeste."""
    counts, files_manifest = {}, []
    with zipfile.ZipFile(dest_path, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for model in _models():
            label = f'{model._meta.app_label}.{model._meta.model_name}'
            n = 0
            with zf.open(f'data/{label}.ndjson', 'w') as out:
                batch = []

                def flush():
                    nonlocal n
                    for rec in serializers.serialize('python', batch):
                        out.write((json.dumps(_clean(rec), cls=DjangoJSONEncoder, ensure_ascii=False) + '\n').encode('utf-8'))
                        n += 1
                    batch.clear()

                for obj in model.objects.order_by('pk').iterator(chunk_size=BATCH):
                    batch.append(obj)
                    if len(batch) >= BATCH:
                        flush()
                if batch:
                    flush()
            counts[label] = n
        for kind, root in (('private', settings.PRIVATE_MEDIA_ROOT), ('public', settings.MEDIA_ROOT)):
            for full, rel in _walk(root):
                arc = f'files/{kind}/{rel}'.replace(os.sep, '/')
                zf.write(full, arc)
                files_manifest.append({'path': arc, 'size': os.path.getsize(full), 'sha256': sha256_file(full)})
        formulas = {}
        try:
            from apps.formulas.infrastructure.models import FormulaVersion
            for v in FormulaVersion.objects.select_related('formula').order_by('formula__code', 'version_no'):
                formulas[v.formula.code] = {'version': v.version_no, 'expression': v.expression}
        except Exception:  # noqa: BLE001 — l'export ne doit jamais échouer pour un détail documentaire
            pass
        manifest = {'format_version': FORMAT_VERSION, 'application': "RISE'ING — logiciel de visite de risques", 'generated_at': datetime.now(timezone.utc).isoformat(),
                    'counts': counts, 'total_records': sum(counts.values()), 'files': files_manifest, 'formulas': formulas}
        zf.writestr('relations.json', json.dumps(relations_map(), ensure_ascii=False, indent=1))
        zf.writestr('README.txt', README)
        zf.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=1))
    return manifest


def verify_export(path: str) -> dict:
    """Relit une archive : chaque fichier doit correspondre à son empreinte et chaque table à son effectif."""
    problems = []
    with zipfile.ZipFile(path) as zf:
        manifest = json.loads(zf.read('manifest.json'))
        for f in manifest['files']:
            h = hashlib.sha256(zf.read(f['path'])).hexdigest()
            if h != f['sha256']:
                problems.append(f"empreinte différente : {f['path']}")
        for label, n in manifest['counts'].items():
            got = sum(1 for _ in io.TextIOWrapper(zf.open(f'data/{label}.ndjson'), encoding='utf-8'))
            if got != n:
                problems.append(f'effectif différent : {label} ({got} au lieu de {n})')
    return {'ok': not problems, 'problems': problems, 'manifest': manifest}
