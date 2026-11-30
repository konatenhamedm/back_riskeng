# RISE'ING — Backend (Django / DRF, Clean Architecture)

Logiciel de visite de risques. Documentation : `docs/01-ANALYSE-BD.md`, `docs/02-PRD.md`, `docs/03-PLAN-ETAPES.md`.

## Démarrage
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # PostgreSQL : créer la base `risqueing_db` (ou DB_ENGINE=django.db.backends.sqlite3)
python manage.py migrate
python manage.py seed_demo        # admin@ / relecteur@ / ingenieur1@ / ingenieur2@riseing.test — Password_Demo_1
python manage.py runserver 8000
python manage.py test apps
```
Swagger (DEBUG) : http://localhost:8000/api/docs/

## Architecture
Une app = un contexte métier : `domain/` (règles pures, sans Django) · `application/` (cas d'usage) ·
`infrastructure/` (modèles ORM) · `interfaces/` (serializers, vues, urls) · `tests/`.
Contextes : common, accounts (✅), directory, missions, questionnaires, inspections, evidence, actions,
valuation, business_interruption, protection, reporting, quality, imports (squelettes).
Erreurs API : `{"detail", "code"}` ; conflits de modification concurrente : HTTP 409.
