# Arcantis Gestion

**Logiciel de gestion hôtelière de bureau, 100 % local, conçu pour une résidence de 42 à 138 logements sur 7 étages.**

![Platform](https://img.shields.io/badge/plateforme-Windows-0078D6?style=flat-square&logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/python-3.8%2B-4F46E5?style=flat-square&logo=python&logoColor=white)
![Build](https://img.shields.io/badge/build-GitHub%20Actions-2EA44F?style=flat-square&logo=githubactions&logoColor=white)
![License](https://img.shields.io/badge/licence-propriétaire-6B7280?style=flat-square)

Courts séjours, longs séjours, chambres, facturation, taxe de séjour, registre de police, cahier de liaison
d'équipe : tout dans une seule application qui tourne sans internet et sans abonnement, sur le PC de la
réception.

<p align="center">
  <img src="docs/screenshots/01-accueil.png" width="800" alt="Tableau de bord">
</p>

---

## Pourquoi ce projet ?

La résidence suivait ses réservations, l'état des chambres et la taxe de séjour dans plusieurs classeurs
Excel séparés, remplis à la main par les réceptionnistes qui se relaient. Ça marchait, jusqu'au jour où une
formule cassée, un fichier écrasé par erreur ou une version différente ouverte sur deux postes faisait perdre
une après-midi à tout reconstituer.

**Arcantis Gestion** est né de ce besoin très concret : un outil qui calcule la taxe de séjour et les
soldes automatiquement, qui ne peut pas être corrompu par une formule effacée, qui fonctionne sans
connexion internet ni abonnement mensuel, et qui respecte les obligations françaises du secteur (TVA,
taxe de séjour, registre des voyageurs) dès la conception — plutôt que d'adapter un PMS international
généraliste qui ne les gère qu'à moitié.

## Sommaire

- [Fonctionnalités](#fonctionnalités)
- [Captures d'écran](#captures-décran)
- [Installation (utilisateur final)](#installation-utilisateur-final)
- [Développement](#développement)
- [Construire l'exécutable](#construire-lexécutable)
- [Architecture du projet](#architecture-du-projet)
- [Confidentialité des données](#confidentialité-des-données)
- [Licence](#licence)

## Fonctionnalités

### Exploitation quotidienne
- **Tableau de bord** : taux d'occupation, arrivées/départs du jour, taxe de séjour due, chiffre d'affaires.
- **Chambres** : état de chaque logement (libre et propre, libre et sale, occupée, réservée, option, hors
  service), mis à jour automatiquement d'après les réservations ; chambre du personnel suivie à part.
- **Plan des étages** : choix de la chambre d'une réservation étage par étage, avec sa disponibilité sur les
  dates demandées.
- **Étages en travaux** : les chambres d'un étage rénové s'ouvrent à la vente en une fois.
- **Ménage** : feuille à cocher et à signer par la femme de chambre, arrivées du jour en priorité, puis saisie
  groupée des chambres terminées.
- **Courts séjours** : réservations avec calcul automatique du montant dû et de la taxe de séjour ;
  annulations conservées avec date, motif et montant gardé ; détection des chevauchements de réservation et des clients fidèles.
- **Longs séjours** : conventions d'hébergement longue durée avec suivi des loyers encaissés mois par mois.
- **Cahier de liaison** : notes partagées entre réceptionnistes qui se relaient, visibles dès l'ouverture
  du programme.

### Facturation et conformité légale française
- **Facturation client** : facture PDF au format légal français (HT/TVA/TTC ou franchise en base selon le
  régime de TVA de l'établissement), numérotation séquentielle et définitive, envoi par email ou impression
  directe.
- **Canaux « Direction »** : invités de la direction (rien à payer, ni hébergement ni taxe) et séjours à montant
  fixe convenu (taxe de séjour comprise). Pour un séjour gratuit, le programme génère une attestation de mise à disposition gracieuse
  au lieu d'une facture.
- **Attestations d'hébergement** : document prêt à imprimer, signer et tamponner par le directeur pour les
  occupants en long séjour (CAF, préfecture, banque, employeur...).
- **Registre des voyageurs** : export PDF des clients sur une période donnée, avec nationalité et pièce
  d'identité quand elles sont renseignées.
- **Déclaration de taxe de séjour** : récapitulatif mensuel prêt à recopier dans la déclaration de la
  commune.

### Administration
- **Grille tarifaire saisonnière** : suggestion automatique du prix/nuit selon le type de logement et la
  période.
- **Utilisateurs et journal d'activité** : comptes facultatifs (nom + code PIN) pour savoir qui a modifié
  un prix ou supprimé une réservation.
- **Copie automatique hors du PC** (clé USB, autre disque) à l'ouverture et à la fermeture du programme.
- **Sauvegarde automatique quotidienne** de la base, en plus de la sauvegarde manuelle, avec restauration
  depuis le programme et copie de sécurité avant chaque mise à jour.
- **Grands volumes** : listes chargées par parties et base indexée, vérifiées avec 150 000 réservations (3 ans à 138
  chambres pleines).
- **Export de rapports** (PDF et/ou Excel) avec choix du contenu et de la période.

## Captures d'écran

Toutes les données affichées ci-dessous sont fictives (générées pour la démonstration).

| | |
|---|---|
| ![Chambres](docs/screenshots/02-chambres.png) **Chambres** | ![Courts séjours](docs/screenshots/03-courts-sejours.png) **Courts séjours** |
| ![Longs séjours](docs/screenshots/04-longs-sejours.png) **Longs séjours** | ![Récapitulatifs](docs/screenshots/05-recapitulatifs.png) **Récapitulatifs & graphiques** |
| ![Plan des étages](docs/screenshots/09-plan-etages.png) **Plan des étages** | ![Étages en travaux](docs/screenshots/10-ouvrir-etage.png) **Ouvrir un étage** |
| ![Feuille de ménage](docs/screenshots/13-feuille-menage.png) **Feuille de ménage** | ![Retour du ménage](docs/screenshots/12-menage-fait.png) **Chambres faites** |
| ![Facturation](docs/screenshots/06-facturation.png) **Paramètres de facturation** | ![Grille tarifaire](docs/screenshots/07-grille-tarifaire.png) **Grille tarifaire** |

<p align="center">
  <img src="docs/screenshots/08-facture-pdf.png" width="500" alt="Facture PDF générée">
  <br><em>Facture PDF générée automatiquement, format légal français</em>
</p>

## Installation (utilisateur final)

Aucune connaissance en informatique n'est requise :

1. Récupérez `GestionArcantis.exe` (voir [Construire l'exécutable](#construire-lexécutable), ou demandez-le
   au mainteneur du projet).
2. Copiez-le dans le même dossier que votre fichier `arcantis.db` existant (ou laissez le programme en créer
   un nouveau au premier lancement).
3. Double-cliquez sur `GestionArcantis.exe`. Aucune installation n'est nécessaire — aucune connexion internet
   n'est requise pour l'utiliser.

Le guide d'utilisation complet, pensé pour une équipe de réception sans compétence technique, est dans
[`LISEZMOI.txt`](LISEZMOI.txt). Le guide illustré en PDF se construit avec `python docs/make_guide.py`.

## Développement

Prérequis : Python 3.8+ (dernière version compatible Windows 7, pour rester utilisable sur du matériel ancien).

```bash
git clone https://github.com/BoulmisAbdennour/arcantis-gestion.git
cd arcantis-gestion
pip install -r requirements.txt
python app.py
```

Au premier lancement, le programme crée `arcantis.db` dans le même dossier et propose d'importer un
classeur Excel existant.

## Construire l'exécutable

Deux options, toutes les deux basées sur [PyInstaller](https://pyinstaller.org/) :

- **Localement, sur Windows** : double-cliquez sur [`build_exe.bat`](build_exe.bat). Il installe les
  dépendances puis génère `dist\GestionArcantis.exe`.
- **Automatiquement, via GitHub Actions** : le workflow [`.github/workflows/build-exe.yml`](.github/workflows/build-exe.yml)
  construit l'exécutable sur un runner Windows à chaque push sur `main` (ou manuellement depuis l'onglet
  *Actions*), et le met à disposition en téléchargement sous forme d'artefact — sans avoir besoin d'une
  machine Windows.

## Architecture du projet

```
pms/
├── app.py                 # Point d'entrée, fenêtre principale, menu
├── db.py                  # Schéma SQLite et toutes les fonctions CRUD
├── floors.py              # Étages, chambres prévues dans les étages en travaux
├── calculations.py        # Calculs métier (taxe de séjour, soldes, recaps)
├── session.py             # Identité de l'utilisateur connecté (facultatif)
├── ui_*.py                # Un module par onglet / composant d'interface
├── pdf_*.py                # Génération des documents PDF (reportlab)
├── exporter.py             # Export Excel (openpyxl)
├── importer.py             # Import depuis un classeur Excel existant
├── tests/                  # Tests automatiques (python -m unittest discover tests)
├── assets/                 # Icônes de l'application
├── docs/                   # Guide PDF (make_guide.py) et captures d'écran
└── .github/workflows/      # Construction automatique de l'exécutable
```

Base technique : Python 3, Tkinter/ttk ([sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme) pour le
thème), SQLite (sans ORM), [ReportLab](https://www.reportlab.com/) pour les PDF, [openpyxl](https://openpyxl.readthedocs.io/)
pour Excel, [PyInstaller](https://pyinstaller.org/) pour la distribution.

## Confidentialité des données

Ce dépôt ne contient **aucune donnée réelle de client ou d'établissement** : le fichier `arcantis.db`
(coordonnées des clients, réservations réelles) est explicitement exclu du suivi de version
(voir [`.gitignore`](.gitignore)) et ne quitte jamais le poste de la réception. Toutes les captures d'écran
de ce README utilisent un jeu de données fictif généré uniquement pour la démonstration.

## Licence

Logiciel propriétaire, développé sur mesure pour une résidence hôtelière déterminée. Le code est rendu public
à titre de démonstration technique ; toute réutilisation commerciale nécessite l'accord de l'auteur.

---

<p align="center">
Développé par <a href="https://github.com/BoulmisAbdennour">Ing. Boulmis Abdennour</a>
</p>
