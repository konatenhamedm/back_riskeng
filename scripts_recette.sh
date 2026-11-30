#!/usr/bin/env sh
# Rejoue la recette automatisée R01–R08 et produit le journal horodaté (à joindre au registre de tests).
# Usage : ./scripts_recette.sh   (depuis backend/, venv activé)
set -u
OUT="docs/recette-$(date +%Y%m%d-%H%M%S).log"
python manage.py test \
  apps.reporting.tests.test_reports.R01SingleSiteTests \
  apps.missions.tests.test_missions.CampaignScopeTests apps.evidence.tests.test_evidence.R02AttachmentAccessTests \
  apps.evidence.tests.test_evidence.R03FieldWorkTests \
  apps.actions apps.inspections \
  apps.valuation.tests.test_capitals.R05Tests \
  apps.business_interruption.tests.test_pe.R06Tests apps.formulas \
  apps.reporting.tests.test_group.R07Tests \
  apps.ops.tests.test_ops.R08ImportTests apps.ops.tests.test_ops.R08BackupRestoreTests \
  -v 2 2>&1 | tee "$OUT" | tail -25
echo "Journal : $OUT"
