#!/usr/bin/env bash
# Préparation idempotente du serveur (Debian + ISPConfig/Apache) pour https://back.riskeng.site
# Exécuté en SSH à chaque déploiement : ne fait que ce qui manque.
# Le site back.riskeng.site doit déjà exister dans ISPConfig (Apache + SSL) ; la racine du site et l'utilisateur d'exécution en sont déduits.
set -euo pipefail

SITE=back.riskeng.site
FRONT_ORIGIN=https://home.riskeng.site
PORT=8020
SERVICE=riseing-backend
DB_NAME=bdrisking
DB_USER=risking
ADMIN_EMAIL_DEFAULT=admin@riskeng.site        # premier compte administrateur (à changer via BOOTSTRAP_ADMIN_EMAIL dans .env avant le 1er déploiement si besoin)

SUDO="sudo"
export DEBIAN_FRONTEND=noninteractive

SITE_ROOT=$(readlink -f "/var/www/$SITE" 2>/dev/null || true)
[ -d "$SITE_ROOT/web" ] || { echo "❌ /var/www/$SITE introuvable : créez d'abord le site $SITE dans ISPConfig."; exit 1; }
# ISPConfig : /var/www/clients/client0/web53 → utilisateur d'exécution "web53", groupe "client0" (comme web48:client0 chez InstaPoint).
# (Le propriétaire du dossier racine peut être un autre compte : on ne s'y fie pas.)
RUN_USER=$(basename "$SITE_ROOT")
RUN_GROUP=$(basename "$(dirname "$SITE_ROOT")")
id "$RUN_USER" >/dev/null 2>&1 || { echo "❌ utilisateur système $RUN_USER introuvable pour $SITE_ROOT"; exit 1; }
getent group "$RUN_GROUP" >/dev/null || RUN_GROUP=$(id -gn "$RUN_USER")
APP=$SITE_ROOT/private/app
WEB=$SITE_ROOT/web
BACKUPS=/var/www/backups/riseing
echo "▶ Site $SITE → $SITE_ROOT (utilisateur $RUN_USER)"

echo "▶ Dépendances système"
for pkg in rsync libpq5 postgresql-client; do dpkg -s "$pkg" >/dev/null 2>&1 || $SUDO apt-get install -y "$pkg" >/dev/null; done

echo "▶ uv + Python 3.13"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | $SUDO env UV_INSTALL_DIR=/usr/local/bin UV_UNMANAGED_INSTALL=/usr/local/bin sh >/dev/null
fi
export UV_PYTHON_INSTALL_DIR=/opt/uv-python
$SUDO env UV_PYTHON_INSTALL_DIR=$UV_PYTHON_INSTALL_DIR uv python install 3.13 >/dev/null
$SUDO chmod -R a+rX /opt/uv-python

echo "▶ Dossiers applicatifs (hors racine web : jamais servis directement)"
$SUDO mkdir -p "$APP" "$APP/private_media" "$BACKUPS"
$SUDO chown -R "$RUN_USER:$RUN_GROUP" "$APP"
$SUDO chown "$RUN_USER:$RUN_GROUP" "$BACKUPS"; $SUDO chmod 700 "$BACKUPS"

cd /tmp
if [ ! -f "$APP/.env" ]; then
  echo "▶ Création de la base $DB_NAME et du .env de production"
  DB_PASS=$(openssl rand -hex 16)
  SECRET=$(openssl rand -hex 40)
  BACKUP_KEY=$(python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())")
  if $SUDO -u postgres psql -Atc "select 1 from pg_roles where rolname='$DB_USER'" | grep -q 1; then
    $SUDO -u postgres psql -qc "ALTER ROLE $DB_USER LOGIN PASSWORD '$DB_PASS'"
  else
    $SUDO -u postgres psql -qc "CREATE ROLE $DB_USER LOGIN PASSWORD '$DB_PASS'"
  fi
  $SUDO -u postgres psql -Atc "select 1 from pg_database where datname='$DB_NAME'" | grep -q 1 \
    || $SUDO -u postgres psql -qc "CREATE DATABASE $DB_NAME OWNER $DB_USER"
  $SUDO -u postgres psql -qc "ALTER DATABASE $DB_NAME OWNER TO $DB_USER"
  $SUDO -u postgres psql -d "$DB_NAME" -qc "ALTER SCHEMA public OWNER TO $DB_USER"
  echo "   tables existantes dans $DB_NAME : $($SUDO -u postgres psql -d "$DB_NAME" -Atc "select count(*) from pg_tables where schemaname='public'")"
  umask 077
  cat > /tmp/riseing.env <<ENV
DEBUG=False
SECRET_KEY=$SECRET
ALLOWED_HOSTS=$SITE
CSRF_TRUSTED_ORIGINS=https://$SITE,$FRONT_ORIGIN
CORS_ALLOWED_ORIGINS=$FRONT_ORIGIN
FRONTEND_URL=$FRONT_ORIGIN
SECURE_SSL_REDIRECT=False
API_DOCS_ENABLED=False
USE_X_FORWARDED_HOST=True
DB_NAME=$DB_NAME
DB_USER=$DB_USER
DB_PASSWORD=$DB_PASS
DB_HOST=127.0.0.1
DB_PORT=5432
PRIVATE_MEDIA_ROOT=$APP/private_media
BACKUP_ENCRYPTION_KEY=$BACKUP_KEY
BOOTSTRAP_ADMIN_EMAIL=$ADMIN_EMAIL_DEFAULT
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
DEFAULT_FROM_EMAIL=RISE'ING <no-reply@riskeng.site>
ENV
  $SUDO install -o "$RUN_USER" -g "$RUN_GROUP" -m 600 /tmp/riseing.env "$APP/.env"
  rm -f /tmp/riseing.env
  umask 022      # le umask 077 ne doit servir qu'au .env : sinon .htaccess et autres fichiers deviendraient illisibles pour Apache
  echo "⚠️  Clé de chiffrement des sauvegardes générée dans $APP/.env (BACKUP_ENCRYPTION_KEY) : copiez-la dans un coffre HORS du serveur."
fi

echo "▶ Outils PostgreSQL de même version que le serveur (sauvegarde restaurable)"
PGMAJOR=$($SUDO -u postgres psql -Atc "show server_version_num" | cut -c1-2)
PGBIN=/usr/lib/postgresql/$PGMAJOR/bin
if [ ! -x "$PGBIN/pg_dump" ]; then $SUDO apt-get install -y "postgresql-client-$PGMAJOR" >/dev/null 2>&1 || echo "⚠️  postgresql-client-$PGMAJOR indisponible : installez-le pour la sauvegarde"; fi
if [ -x "$PGBIN/pg_dump" ] && ! $SUDO grep -q '^PG_BIN_DIR=' "$APP/.env"; then
  echo "PG_BIN_DIR=$PGBIN" | $SUDO tee -a "$APP/.env" >/dev/null
fi

[ -f "$APP/.env" ] && $SUDO chown "$RUN_USER:$RUN_GROUP" "$APP/.env" && $SUDO chmod 600 "$APP/.env"

# Clés ajoutées après coup : réparées aussi sur un .env déjà existant (idempotent)
ensure_env() { $SUDO grep -q "^$1=" "$APP/.env" || echo "$1=$2" | $SUDO tee -a "$APP/.env" >/dev/null; }
ensure_env USE_X_FORWARDED_HOST True
ensure_env API_DOCS_ENABLED False

# Un .env laissé à la racine web serait téléchargeable publiquement : on le retire (sauvegarde privée).
if [ -f "$WEB/.env" ]; then
  echo "⚠️  $WEB/.env retiré de la racine web"
  $SUDO mkdir -p "$SITE_ROOT/private" && $SUDO mv "$WEB/.env" "$SITE_ROOT/private/old.env" && $SUDO chmod 600 "$SITE_ROOT/private/old.env"
fi

echo "▶ Virtualenv Python 3.13"
[ -x "$APP/.venv/bin/python" ] || $SUDO -u "$RUN_USER" env UV_CACHE_DIR=/tmp/uv-cache-$RUN_USER UV_PYTHON_INSTALL_DIR=$UV_PYTHON_INSTALL_DIR uv venv --python 3.13 "$APP/.venv"

echo "▶ Service systemd $SERVICE"
if [ ! -f /etc/systemd/system/$SERVICE.service ]; then
  ss -ltn | grep -q ":$PORT " && { echo "❌ port $PORT déjà utilisé : changez PORT dans scripts/server-setup.sh"; exit 1; }
fi
$SUDO tee /etc/systemd/system/$SERVICE.service >/dev/null <<UNIT
[Unit]
Description=RISE'ING backend (gunicorn)
After=network.target postgresql.service

[Service]
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=$APP
ExecStart=$APP/.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:$PORT --workers 3 --timeout 120 --forwarded-allow-ips=127.0.0.1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
$SUDO systemctl daemon-reload
$SUDO systemctl enable "$SERVICE" >/dev/null 2>&1

echo "▶ Apache : proxy vers gunicorn (.htaccess dans la racine web)"
$SUDO tee "$WEB/.htaccess" >/dev/null <<HT
# Géré par le déploiement (scripts/server-setup.sh)
RewriteEngine On
RequestHeader set X-Forwarded-Proto "https" env=HTTPS
# Fichiers réels servis par Apache, le reste par Django (les pièces restent privées : aucun lien media public)
RewriteCond %{REQUEST_FILENAME} !-f
RewriteRule ^/?(.*)\$ http://127.0.0.1:$PORT/\$1 [P,L]
HT
$SUDO chown -h "$RUN_USER:$RUN_GROUP" "$WEB/.htaccess"
$SUDO chmod 644 "$WEB/.htaccess"

echo "▶ Sauvegarde quotidienne (RPO ≤ 24 h) : base + pièces, chiffrées, 14 conservées"
$SUDO tee /etc/cron.d/riseing-backup >/dev/null <<CRON
# Géré par le déploiement (scripts/server-setup.sh)
30 2 * * * $RUN_USER cd $APP && .venv/bin/python manage.py backup --out $BACKUPS >> $BACKUPS/backup.log 2>&1 && ls -1dt $BACKUPS/backup-* | tail -n +15 | xargs -r rm -rf
CRON
$SUDO chmod 644 /etc/cron.d/riseing-backup
echo "✅ Serveur prêt"
