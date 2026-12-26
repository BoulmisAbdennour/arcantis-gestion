"""Identité de la personne connectée pour la session en cours (pour le
journal d'activité et le suivi du ménage). Optionnel : tant qu'aucun
membre du personnel n'est enregistré dans Paramètres > Utilisateurs,
l'application fonctionne sans connexion, comme avant."""

_current_user = None


def set_current_user(name):
    global _current_user
    _current_user = name


def current_user():
    return _current_user or "Non identifié"


def is_logged_in():
    return _current_user is not None
