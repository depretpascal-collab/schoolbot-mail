# Appel aux dons Educlan
- [x] Vérifier la page de dons et la mission d’Educlan.
- [x] Ajouter le bouton et le message de gratuité dans le programme et sa page de présentation.
- [x] Afficher l’encart au premier lancement, après mise à jour et toutes les 10 ouvertures.
- [x] Vérifier les règles par tests et l’encart dans le programme.

# Bouton SchoolBot.be
- [x] Bouton « SchoolBot.be » dans l’en-tête du programme (ouvre le site dans le navigateur système).
- [x] Bouton « SchoolBot.be » dans l’en-tête de la page de présentation.
- [x] Test de régression sur le lien fixe.

## Logo SchoolBot Mail (12/10)
- [x] Quatre concepts dessinés, chacun vérifié sur fond clair et sur fond sombre.
- [x] Choix de Pascal : le nom seul (avec le « o » en bouton d’allumage) pour l’en-tête, le carré « barres de tri + flèche » pour l’icône.
- [x] Fichiers livrés en PNG à fond transparent et en JPEG sur fond blanc.
- [x] Logo placé dans l’en-tête de la page de présentation et dans celui de l’assistant (1.16) ; icône d’onglet remplacée ; 10 tests de régression OK.
- [ ] Construction GitHub relancée pour publier la 1.16 (à lancer par Pascal : Actions → Build desktop → Run workflow).

## Traçabilité des mails traités (17/12)
- [x] Enregistrer chaque réponse dans les messages envoyés de la boîte d’origine.
- [x] Marquer le mail reçu comme répondu, sans le déplacer ni l’effacer.
- [x] Conserver un écran de suivi local après fermeture et réouverture du programme.
- [x] Ajouter les tests de régression et vérifier le parcours complet (13 tests OK, suivi contrôlé dans la fenêtre).
- [ ] Construction GitHub de la 1.17 et essai sur une vraie boîte (à lancer par Pascal : Actions → Build desktop → Run workflow).

## Accès Microsoft 365 (enseignementbw.be)
- [ ] Message d’approbation envoyé au service informatique (support@enseignementbw.be, copie da2-it@brabantwallon.be) — attend Pascal.
- [ ] Reconnexion de jennifer.duhait@enseignementbw.be une fois l’accès approuvé.

## Relais SchoolBot.be ↔ ProEco 4/5 (17/12)
- [x] Choisir un programme de bureau séparé, sans connexion mail ni autorisation Microsoft ; SchoolBot Mail reste inchangé.
- [x] Créer l'instance séparée : propre fenêtre, propre port, propre icône, aucune lecture de boîte mail.
- [x] Les deux sens dès la première version (choix de Pascal) : ProEco → SchoolBot et SchoolBot → ProEco.
- [x] Lire .csv, .tsv et .xlsx, reconnaître les colonnes, contrôler doublons et valeurs vides, exporter en CSV ou .xlsx.
- [x] Tests de régression du relais (25 tests OK) et parcours vérifié dans la fenêtre du programme.
- [ ] Construction GitHub du relais en .exe et .app (à lancer par Pascal : Actions → Build desktop → Run workflow).
- [ ] Icône macOS du relais (l'icône Windows est prête) — à faire quand le relais sera construit sur GitHub.
- [ ] Recevoir le fichier ProEco 4 d’attributions des enseignants anonymisé (seul fichier repéré pour l’instant) — attend Pascal.
- [ ] Recevoir ou obtenir ensuite un export ProEco 4 des élèves et classes — attend Pascal.
- [ ] ProEco 5 : reprendre seulement si Pascal obtient plus tard un exemple de fichier ou un accès de test ; aucun fichier disponible actuellement.
- [ ] Ajuster les colonnes reconnues sur les vrais fichiers ProEco reçus.
- [ ] Objectif final : mise à jour ProEco ↔ SchoolBot en un clic après configuration initiale, et non simple conversion manuelle.
- [x] Préciser le mode d'export sur le PC ProEco 4 : Pascal confirme un export manuel depuis ProEco.
- [ ] Vérifier les possibilités d'import ProEco 4 pour les données visées — attend Pascal et un environnement de test.
- [ ] Automatiser le traitement après export manuel sans annoncer une synchronisation intégrale — attend le fichier d'attributions anonymisé et un accès SchoolBot de test.
- [ ] Valider les échanges authentifiés avec SchoolBot, les identifiants de rapprochement et les règles de conflits avant toute mise à jour automatique — attend les formats réels et l'accès de test.

### Échange base à base (demande de Pascal, 17/12)
- [x] Trouver le mode d'accès officiel à la base ProEco 4 : Firebird, comptes externes IDD<licence>L / E remis par Infodidac sur formulaire.
- [x] Relais 1.1 : connexion directe à la base ProEco en lecture seule, plan de la base téléchargeable, lecture d'une table puis contrôle et export (32 tests OK, essai réel sur une base Firebird fictive).
- [ ] Formulaire Infodidac « Demande des codes d'accès » signé par la direction et envoyé — attend Pascal / l'école.
- [ ] Premier essai sur un PC ProEco réel (Firebird 2.5, bibliothèque 32 ou 64 bits) et envoi du plan de la base — attend le mot de passe Infodidac.
- [ ] Régler les correspondances élèves / enseignants / classes / attributions sur les vraies tables — attend le plan de la base.
- [x] Relais 1.2 : mode démonstration pour les visites d'écoles (école inventée, aucun code d'accès, rappel visible que ProEco n'est jamais modifié et reste le logiciel des envois officiels) — 33 tests OK, parcours vérifié dans la fenêtre.
- [ ] Envoi direct vers la base SchoolBot.be en un clic (clé d'école, point de réception existant à essayer et à compléter pour classes et attributions) — à faire dans le projet SchoolBot.be et dans le relais.
- [ ] Retour SchoolBot → base ProEco (compte d'écriture) — seulement après accord explicite de Pascal et essai sur une copie de ProEco.

