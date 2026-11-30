"""Sauvegarde et restauration (CdC §6) : base PostgreSQL (pg_dump) + pièces (archive tar), manifeste d'intégrité, chiffrement optionnel.

La restauration se fait sur un environnement ISOLÉ (autre base, autre dossier de fichiers) puis se VÉRIFIE : effectifs, empreintes des fichiers,
ouverture d'un rapport publié et de ses pièces. C'est la procédure de recette R08 « restaurer la sauvegarde et ouvrir un rapport ainsi que ses preuves »."""
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
from datetime import datetime, timezone

import psycopg
from django.conf import settings
from django.db import connection

from apps.ops.application.reversibility import _walk, sha256_file
from apps.ops.infrastructure import crypto

TABLES = ['accounts_user', 'directory_organization', 'directory_site', 'missions_mission', 'missions_missionsite', 'inspections_control', 'evidence_evidence', 'actions_action',
          'valuation_building', 'valuation_equipment', 'valuation_stockitem', 'business_interruption_scenario', 'reporting_report', 'reporting_reportfile', 'formulas_formulaversion',
          'accounts_auditlog']


class OpsError(Exception):
    pass


def _db() -> dict:
    d = settings.DATABASES['default']
    if 'postgresql' not in d['ENGINE']:
        raise OpsError('Sauvegarde et restauration : PostgreSQL requis (DB_ENGINE=django.db.backends.postgresql).')
    return d


def _bin(name: str) -> str:
    """Binaire PostgreSQL : PG_BIN_DIR s'il est défini, sinon le PATH."""
    return os.path.join(settings.PG_BIN_DIR, name) if getattr(settings, 'PG_BIN_DIR', '') else name


def parse_major(version_output: str) -> int:
    """Version majeure d'un `pg_dump --version` : « pg_dump (PostgreSQL) 16.13 (Ubuntu 16.13-0ubuntu0.24.04.1) », « … 18.4 », « … 17devel »…"""
    import re
    m = re.search(r'\(PostgreSQL\)\s+(\d+)', version_output) or re.search(r'\b(\d{1,2})(?:\.\d+)?\b', version_output)
    if not m:
        raise OpsError(f'Version de pg_dump illisible : {version_output.strip()[:80]!r}')
    return int(m.group(1))


def check_tools() -> dict:
    """pg_dump doit avoir la MÊME version majeure que le serveur : plus ancien, PostgreSQL refuse la sauvegarde ; plus récent, elle n'est pas restaurable. Message explicite plutôt qu'un échec obscur."""
    server = connection.pg_version // 10000 if connection.pg_version >= 100000 else connection.pg_version // 100
    try:
        out = subprocess.run([_bin('pg_dump'), '--version'], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        raise OpsError('pg_dump introuvable : installez le client PostgreSQL ou définissez PG_BIN_DIR.')
    client = parse_major(out)
    if client < server:
        raise OpsError(f'pg_dump {client} est plus ancien que le serveur PostgreSQL {server} : définissez PG_BIN_DIR vers des outils en version {server}.')
    if client > server:      # un pg_dump plus récent écrit des paramètres inconnus du serveur (ex. transaction_timeout, PG 17) : la sauvegarde ne se restaurerait pas
        raise OpsError(f'pg_dump {client} est plus récent que le serveur PostgreSQL {server} : la sauvegarde ne serait pas restaurable sur ce serveur. Définissez PG_BIN_DIR vers des outils en version {server}.')
    return {'server': server, 'client': client}


def tools_available() -> bool:
    try:
        check_tools()
        return True
    except OpsError:
        return False


def _env(d: dict) -> dict:
    return {**os.environ, 'PGPASSWORD': str(d.get('PASSWORD') or '')}


def _pg_args(d: dict) -> list[str]:
    return ['-h', str(d.get('HOST') or 'localhost'), '-p', str(d.get('PORT') or 5432), '-U', str(d.get('USER') or 'postgres')]


def _run(cmd: list[str], env: dict):
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if r.returncode != 0:
        raise OpsError(f"{cmd[0]} a échoué : {r.stderr.strip()[:500]}")
    return r


def _tar(dest: str, roots: dict[str, str]):
    with tarfile.open(dest, 'w:gz') as t:
        for arc, root in roots.items():
            if os.path.isdir(str(root)):
                t.add(str(root), arcname=arc)


def table_counts() -> dict:
    out = {}
    with connection.cursor() as c:
        for t in TABLES:
            c.execute(f'SELECT count(*) FROM {t}')
            out[t] = c.fetchone()[0]
    return out


def file_manifest() -> dict:
    return {f'private/{rel}'.replace(os.sep, '/'): {'size': os.path.getsize(full), 'sha256': sha256_file(full)} for full, rel in _walk(settings.PRIVATE_MEDIA_ROOT)} \
        | {f'public/{rel}'.replace(os.sep, '/'): {'size': os.path.getsize(full), 'sha256': sha256_file(full)} for full, rel in _walk(settings.MEDIA_ROOT)}


def create_backup(out_dir: str, *, key: str | None = None) -> dict:
    """Crée `out_dir/backup-AAAAMMJJ-HHMMSS/` : db.dump, files.tar.gz, manifest.json (chiffrés en .enc si `key`)."""
    d = _db()
    check_tools()
    t0 = time.time()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    target = os.path.join(out_dir, f'backup-{stamp}')
    os.makedirs(target, exist_ok=True)
    dump, tar = os.path.join(target, 'db.dump'), os.path.join(target, 'files.tar.gz')
    _run([_bin('pg_dump'), '-Fc', '--no-owner', '-f', dump, *_pg_args(d), d['NAME']], _env(d))
    _tar(tar, {'private': settings.PRIVATE_MEDIA_ROOT, 'public': settings.MEDIA_ROOT})
    manifest = {'format_version': '1.0', 'created_at': datetime.now(timezone.utc).isoformat(), 'database': d['NAME'], 'tables': table_counts(), 'files': file_manifest(),
                'dump_sha256': sha256_file(dump), 'files_archive_sha256': sha256_file(tar), 'encrypted': bool(key), 'duration_seconds': round(time.time() - t0, 2)}
    with open(os.path.join(target, 'manifest.json'), 'w') as fh:
        json.dump(manifest, fh, indent=1, ensure_ascii=False)
    if key:
        for name in ('db.dump', 'files.tar.gz'):
            crypto.encrypt_file(os.path.join(target, name), os.path.join(target, name + '.enc'), key)
            os.remove(os.path.join(target, name))
    manifest['path'] = target
    return manifest


def restore_backup(src_dir: str, *, target_db: str, files_dir: str, key: str | None = None) -> dict:
    """Restaure dans une base NEUVE `target_db` et un dossier `files_dir` : jamais sur la base courante."""
    d = _db()
    if target_db == d['NAME']:
        raise OpsError('Refus : la restauration ne s’écrit jamais sur la base courante. Choisissez une base isolée.')
    check_tools()
    t0 = time.time()
    manifest = json.load(open(os.path.join(src_dir, 'manifest.json')))
    work = tempfile.mkdtemp(prefix='rg-restore-')
    try:
        paths = {}
        for name in ('db.dump', 'files.tar.gz'):
            enc = os.path.join(src_dir, name + '.enc')
            if os.path.exists(enc):
                if not key:
                    raise OpsError('Sauvegarde chiffrée : la clé de chiffrement est requise.')
                paths[name] = os.path.join(work, name)
                crypto.decrypt_file(enc, paths[name], key)
            else:
                paths[name] = os.path.join(src_dir, name)
        if sha256_file(paths['db.dump']) != manifest['dump_sha256'] or sha256_file(paths['files.tar.gz']) != manifest['files_archive_sha256']:
            raise OpsError('Sauvegarde altérée : empreinte différente de celle du manifeste.')
        env = _env(d)
        _run([_bin('createdb'), *_pg_args(d), target_db], env)
        _run([_bin('pg_restore'), '--no-owner', '--exit-on-error', '-d', target_db, *_pg_args(d), paths['db.dump']], env)
        os.makedirs(files_dir, exist_ok=True)
        with tarfile.open(paths['files.tar.gz']) as t:
            t.extractall(files_dir, filter='data')
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {'database': target_db, 'files_dir': files_dir, 'duration_seconds': round(time.time() - t0, 2)}


def drop_database(name: str):
    d = _db()
    if name == d['NAME']:
        raise OpsError('Refus de supprimer la base courante.')
    _run([_bin('dropdb'), '--if-exists', *_pg_args(d), name], _env(d))


def verify_restore(src_dir: str, *, target_db: str, files_dir: str) -> dict:
    """Contrôle d'une restauration, indépendamment de Django : effectifs, empreintes de fichiers, puis ouverture d'un rapport publié et de ses pièces."""
    d = _db()
    manifest = json.load(open(os.path.join(src_dir, 'manifest.json')))
    problems, checks = [], {}
    with psycopg.connect(host=d.get('HOST') or 'localhost', port=d.get('PORT') or 5432, user=d.get('USER'), password=d.get('PASSWORD') or None, dbname=target_db) as conn:
        cur = conn.cursor()
        for t, n in manifest['tables'].items():
            cur.execute(f'SELECT count(*) FROM {t}')
            got = cur.fetchone()[0]
            if got != n:
                problems.append(f'effectif {t} : {got} au lieu de {n}')
        checks['tables'] = len(manifest['tables'])
        bad = 0
        for rel, meta in manifest['files'].items():
            p = os.path.join(files_dir, rel)
            if not os.path.exists(p) or sha256_file(p) != meta['sha256']:
                bad += 1
                problems.append(f'fichier absent ou altéré : {rel}')
        checks['files'] = len(manifest['files'])
        cur.execute("SELECT r.id, r.version_no, r.mission_site_id, r.snapshot FROM reporting_report r WHERE r.status = 'PUBLISHED' ORDER BY r.published_at DESC LIMIT 1")
        row = cur.fetchone()
        if row:
            rid, version, site_id, snapshot = row
            cur.execute("SELECT format, file, sha256 FROM reporting_reportfile WHERE report_id = %s", (rid,))
            files = cur.fetchall()
            opened = {}
            for fmt, path, sha in files:
                full = os.path.join(files_dir, 'private', path)
                ok = os.path.exists(full) and sha256_file(full) == sha
                opened[fmt] = ok
                if not ok:
                    problems.append(f'rapport publié : fichier {fmt} illisible ({path})')
            if opened.get('PDF'):
                with open(os.path.join(files_dir, 'private', next(p for f, p, _ in files if f == 'PDF')), 'rb') as fh:
                    if not fh.read(5) == b'%PDF-':
                        problems.append('rapport publié : le PDF restauré est invalide')
            if not snapshot:
                problems.append('rapport publié : instantané de données vide')
            n_ev = 0
            if site_id:
                cur.execute("SELECT file FROM evidence_evidence WHERE mission_site_id = %s", (site_id,))
                for (path,) in cur.fetchall():
                    n_ev += 1
                    if not os.path.exists(os.path.join(files_dir, 'private', path)):
                        problems.append(f'preuve manquante : {path}')
            checks['report'] = {'id': str(rid), 'edition': version, 'files_ok': opened, 'evidence_files': n_ev}
        else:
            checks['report'] = None
    return {'ok': not problems, 'problems': problems, 'checks': checks}
