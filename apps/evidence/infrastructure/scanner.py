"""Analyse des fichiers déposés. Détecte la chaîne de test EICAR ; un antivirus réel (ClamAV via clamd) se branche ici
en renvoyant INFECTED / CLEAN pour le contenu fourni (variable CLAMD_ENABLED à implémenter côté déploiement)."""
EICAR = b'X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*'


def scan(content: bytes) -> str:
    return 'INFECTED' if EICAR in content else 'CLEAN'
