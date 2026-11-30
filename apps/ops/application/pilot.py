"""Jeu pilote synthétique au format du modèle de classeur (feuilles « Checklist » et « Sites »), pour la reprise et la recette R08.

Volumétrie du cahier des charges : 5 établissements × 160 contrôles = 800 lignes de contrôle. Le classeur réel n'ayant pas été fourni,
ce jeu est FICTIF ; il sert à vérifier l'importeur (effectifs, absence de doublons, lignes vierges préallouées, relance)."""
from openpyxl import Workbook

THEMES = ['Incendie', 'Électricité', 'Protection', 'Organisation', 'Environnement', 'Sûreté', 'Maintenance', 'Utilités']
MODULES = ['', '', '', 'Chaîne du froid', 'Agro-industrie']
MODES = ['Observation directe ; Essai documenté', 'Déclaration d’entretien', 'Observation directe', 'Essai documenté']
SITES = [('PIL-01', 'Usine de transformation Nord', 'Zone industrielle de Yopougon', 'Abidjan', 'Agro-industrie', 'Société YESHI Industries'),
         ('PIL-02', 'Entrepôt frigorifique', 'Port d’Abidjan, lot 12', 'Abidjan', 'Chaîne du froid', 'Société YESHI Logistique'),
         ('PIL-03', 'Plantation et séchoir', 'Route de Daloa', 'Daloa', 'Agro-industrie', 'Société YESHI Agro'),
         ('PIL-04', 'Siège administratif', 'Plateau, rue du Commerce', 'Abidjan', 'Tertiaire', 'Groupe YESHI'),
         ('PIL-05', 'Usine de transformation Nord', 'Zone industrielle de Bouaké', 'Bouaké', 'Agro-industrie', 'Société YESHI Industries')]   # même nom que PIL-01 : établissement distinct


def build_pilot_workbook(path: str, *, questions: int = 160, blank_rows: int = 12) -> dict:
    wb = Workbook()
    ws = wb.active
    ws.title = 'LISEZ-MOI'
    ws['A1'] = 'Jeu pilote fictif — RISE’ING (recette R08)'
    ck = wb.create_sheet('Checklist')
    ck.append(['Code *', 'Thème *', 'Module d’activité', 'Question *', 'Consigne', 'Vérification attendue', 'Mode de vérification', 'Obligatoire'])
    ck.append(['#EXEMPLE-01', 'Incendie', '', 'Ligne d’exemple ignorée', '', '', '', 'Oui'])
    for i in range(questions):
        theme, module = THEMES[i % len(THEMES)], MODULES[i % len(MODULES)]
        ck.append([f'Q-{i + 1:03d}', theme, module, f'Contrôle {i + 1} : point de vérification relatif au thème « {theme} » ?', 'Consigne de contrôle', 'Document ou constat attendu', MODES[i % len(MODES)], 'Oui' if i % 5 else 'Non'])
    for j in range(blank_rows):          # emplacements vides préalloués : code numéroté, aucun contenu
        ck.append([f'Q-{questions + j + 1:03d}', None, None, None, None, None, None, None])
    ck.append([None] * 8)
    st = wb.create_sheet('Sites')
    st.append(['Code site', 'Nom du site *', 'Adresse', 'Ville', 'Activité', 'Société exploitante'])
    for s in SITES:
        st.append(list(s))
    st.append(['PIL-06', None, None, None, None, None])     # emplacement vide
    other = wb.create_sheet('Guide')
    other['A1'] = 'Feuille ignorée par l’importeur'
    wb.save(path)
    return {'questions': questions, 'sites': len(SITES), 'control_lines': questions * len(SITES), 'blank_slots': blank_rows + 1, 'sheets': wb.sheetnames}
