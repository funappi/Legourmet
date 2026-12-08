<div align="center">

  <h1>🍳 Le Gourmet Premium</h1>
  <p><b>Laboratoire d'Alchimie Culinaire Assisté par IA & Générateur Multi-Variantes</b></p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+" />
    <img src="https://img.shields.io/badge/Flask-3.0-000000?style=for-the-badge&logo=flask&logoColor=white" alt="Flask 3.0" />
   <img src="https://img.shields.io/badge/Groq_API-Llama3.1-f43f5e?style=for-the-badge&logo=openai&logoColor=white" alt="Groq API Llama3.1" />
    <img src="https://img.shields.io/badge/SQLite3-Database-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite3" />
    <img src="https://img.shields.io/badge/Frontend-Vanilla_JS_/_CSS3-E34F26?style=for-the-badge&logo=html5&logoColor=white" alt="Vanilla JS" />
  </p>

  <p>
    <i>Une application web full-stack d'alchimie culinaire. Transformez vos contraintes réelles (ingrédients du frigo, matériel disponible, régime et audace) en recettes gastronomiques déclinées en 4 variantes nutritionnelles.</i>
  </p>

</div>

<p align="center">
  <a href="https://funappi.github.io/Legourmet/"><b>Ouvrir l'application</b></a>
</p>

<p align="center">
  <img src="docs/apercu.png" alt="Accueil du Gourmet en thème sombre : réglages à gauche, idées de plats au centre" width="900">
</p>

<p align="center">
  <img src="docs/planning.png" alt="Planning de la semaine" width="440">
  <img src="docs/clair.png" alt="Thème clair" width="440">
</p>

---

## 📖 Sommaire

- [À propos du projet](#-à-propos-du-projet)
- [Fonctionnalités clés](#-fonctionnalités-clés)
- [Menu, planning & liste de courses](#️-menu-planning--liste-de-courses)
- [Importer une recette (TikTok, Instagram, YouTube, article)](#-importer-une-recette-tiktok-instagram-youtube-article)
- [Architecture & Pipeline IA](#️-architecture--pipeline-ia)
- [Structure du Projet](#-structure-du-projet)
- [Documentation de l'API REST](#-documentation-de-lapi-rest)
- [Installation & Lancement Local](#-installation--lancement-local)
- [Déploiement & CI/CD (GitHub Actions)](#️-déploiement--cicd-github-actions)
- [Design System & Thèmes](#-design-system--thèmes)

---

## 💡 À propos du projet

**Le Gourmet Premium** résout le problème classique du *"Qu'est-ce qu'on mange ce soir ?"* en combinant la précision d'une base de données locale (SQLite) et la créativité d'un grand modèle de langage (Llama 3.1 via Groq API).

Contrairement aux générateurs de recettes génériques :
1. **Il respecte la réalité physique de votre cuisine** : Si vous n'avez qu'un *Airfryer* ou un *Micro-ondes*, l'IA réinvente la méthode de cuisson sans inventer d'étapes impossibles.
2. **Il verrouille le domaine culinaire (Sucré / Salé)** : Impossible d'obtenir du poulet ou des lardons dans une crêpe ou un tiramisu protéiné.
3. **Il décline chaque idée en 4 variantes scientifiques** : *Original*, *Healthy*, *Protéiné* et *Gourmand*.
4. **Il garde une base de référence locale** : la base SQLite (≈ 95 ingrédients avec leurs calories) alimente l'autocomplétion et les roulettes. Les macronutriments affichés sur la fiche sont des **estimations du LLM** par portion : à prendre comme un ordre de grandeur, pas comme une mesure.

---

## 🌟 Fonctionnalités clés

### 🧠 Moteur d'Idéation & de Déclinaison (2 Phases)
* **Phase 1 — Idéation** : À partir de vos envies ou de vos restes, l'application génère **3 concepts culinaires uniques**. Si vous demandez un plat précis (ex: *"Lasagnes"*), le moteur verrouille ce choix et vous propose 3 déclinaisons de ce même plat.
* **Phase 2 — Génération des 4 Variantes** : L'idée sélectionnée est déclinée simultanément en :
  * **✨ Original** : La recette authentique avec un twist optionnel.
  * **🌿 Healthy** : Réduction des sucres et gras ajoutés, enrichissement en fibres et légumes.
  * **💪 Protéiné** : Augmentation significative de l'apport protéique avec des ingrédients adaptés au domaine (skyr/whey pour le sucré, volaille/œufs/tofu pour le salé).
  * **🧀 Gourmand** : Accentuation du caractère riche et réconfortant.

### 🍳 Filtres & Réalité de la Cuisine
* **Matériel exclusif (Liste fermée)** : Four, Micro-ondes, Airfryer, Plaques de cuisson.
* **Type de plat strict** : Verrouillage absolu Salé / Sucré.
* **Profils & Régimes** : Végétarien, Végan, Sans Gluten, Sans Lactose.
* **Styles de cuisson & Fusions** : Sauté au Wok, Mijoté, Vapeur, Papillote, Frit, Rôti, etc.
* **Moment du repas** : *Entrée*, *Plat* ou *Dessert* (Dessert bascule automatiquement sur Sucré).
* **Curseurs de personnalisation** : Audace culinaire (*Classique*, *Original*, *Aventure*) et Complexité (*Fast Food*, *Amateur*, *Michelin*).

### 🛠️ Outils UX & Confort
* **Mr. Cook Widget** : Calculateur dynamique de portions réajustant automatiquement les grammages en direct.
* **Checklist interactive** : Cocher les ingrédients au fur et à mesure des courses et les étapes pendant la cuisine.
* **Exportation Notes & Screenshot** : Copie de la liste de courses dans le presse-papier et génération d'une capture d'écran HD nettoyée (via `html2canvas`) adaptée au thème (Clair/Sombre).
* **Système de Favoris** : Sauvegarde locale de vos recettes préférées dans le `localStorage`.
* **Écran d'accueil** : trois étapes, des idées cliquables qui pré-remplissent le champ d'inspiration et un bouton « Surprends-moi ».
* **Écran de chargement plein écran** : étape en cours (1/2 idées, 2/2 recette), phrases d'attente, message si le serveur est lent, bouton Annuler. En cas d'échec (serveur injoignable, trop de requêtes, délai de 60 s dépassé), un message clair et un bouton Réessayer remplacent l'ancien `alert()`.
* **« Essaie encore »** relance réellement la génération d'idées en évitant celles déjà vues (`avoid_titles`).
* **Saisie des ingrédients** : `Entrée` valide le texte tapé comme tag libre, qui reste toujours proposé dans les suggestions. Le thème choisi est mémorisé.
* **Préférences** (bouton en haut à droite) : deux zones de texte libres, **« Mes préférences »** et **« Ce que je n'aime pas ou allergies »**, mémorisées dans le `localStorage` et lues telles quelles par l'IA ; l'appli en déduit aussi une liste d'éléments à contrôler (allergènes de l'UE reconnus). Réglages par défaut repliables (personnes, équipement, régime, épices, cuisines). Une section **« PROFIL UTILISATEUR »** est ajoutée au prompt système (plus un rappel final) ; le serveur **vérifie** ensuite la réponse du LLM et redemande une fois si un élément interdit s'y trouve, donc la recette de base les évite d'emblée. En dernier recours, le navigateur surligne l'ingrédient fautif et propose « Corriger avec l'IA ». Cela réduit le risque mais ne le supprime pas.
* **Historique** : les 20 dernières recettes générées (réouverture en un clic, suppression, vidage), tenues à jour après chaque ajustement.
* **Ajuster en une phrase** (« sans four », « moins épicé », « pour 4 avec ce qu'il me manque ») avec bouton *Revenir*, et **Régénérer cette version** sans toucher aux 3 autres.

---

## 🗓️ Menu, planning & liste de courses

Un seul plat est généré à la fois (ménage le quota du plan gratuit de Groq).
- **Menu** : coche 2 ou 3 services (Entrée / Plat / Dessert). Le premier plat s'affiche, puis « Plat suivant » génère le suivant. « Autre plat » en propose un autre pour le service affiché.
- **Planning** (bouton « Planning » en haut) : jours, midi/soir, services, personnes, variété. Le premier repas est généré ; les autres, listés à droite, se génèrent au clic. Case « je n'aime pas » + « Remplacer la sélection » : les plats cochés sont vidés et jamais reproposés.
- **Liste de courses** : ingrédients fusionnés par rayon, « j'ai déjà », garde-manger mémorisé (`lg_pantry`), copier / partager.
- **Backend** : route `POST /generate-meal` (un plat) dans `Gourmet/app.py` ; recoller le fichier sur PythonAnywhere puis Reload.

---

## 🔗 Importer une recette (TikTok, Instagram, YouTube, article)

En haut de la page, un sélecteur passe de **🧑‍🍳 Création** à **🔗 Internet** (l'un ou l'autre ; mode au démarrage réglable dans Préférences, Création par défaut). Les outils (Planning, Préférences, Historique, Favoris) sont dans le menu ☰ en haut à droite. Dans le mode Internet, on colle un lien, et le chef renvoie une fiche Le Gourmet **en français**, en **métrique pour 1 personne**, affichée ensuite dans les unités choisies (Préférences > Unités : métrique / US, °C / °F / thermostat). La fiche s'ouvre pour le nombre de personnes de l'original et garde le lien vers la source. Les versions Healthy, Protéiné et Gourmand se génèrent au clic à partir de la recette importée.

| Source | Ce que le serveur lit |
|---|---|
| **TikTok** | La légende, via l'oEmbed officiel (`www.tiktok.com/oembed`, sans clé). Liens courts résolus. |
| **Instagram** | La légende d'un post ou d'un Reel public : page *embed* d'Instagram, puis oEmbed sans jeton de Meta, puis balises `og`. |
| **YouTube** | Titre + description complète de la vidéo. |
| **Article / blog** | Les données structurées `schema.org/Recipe` (JSON-LD) quand elles existent, sinon le texte de l'article. |
| **Texte collé** | Légende, commentaire épinglé, page… dans n'importe quelle langue. |
| **Vidéo sans texte** | Transcription **Whisper** (Groq, clé de l'utilisateur) : soit le fichier envoyé depuis le site (25 Mo max), soit l'audio récupéré par le serveur si `yt-dlp` est installé. Case « Écouter la vidéo automatiquement » : seulement quand la légende ne contient pas la recette. |

**Coût en quota** : 1 appel IA par import, + 1 transcription si la vidéo est écoutée.

**Partage depuis le téléphone** : une fois l'appli installée (Android), Le Gourmet apparaît dans le menu *Partager* de TikTok / Instagram (`share_target` du manifeste). Un lien `index.html?import=<url>` ouvre aussi l'import pré-rempli.

**PythonAnywhere (compte gratuit)** : les sorties Internet passent par une liste de sites autorisés. `www.tiktok.com`, `.instagram.com`, `.facebook.com`, `.cdninstagram.com`, `.fbcdn.net` et `api.groq.com` en font partie. Les blogs non autorisés passent automatiquement par `api.allorigins.win` ; si ça échoue, le site propose de coller le texte. Un compte payant n'a pas cette limite.

---

## 🏗️ Architecture & Pipeline IA

Le système repose sur un **moteur hybride dégroupé** où Python joue le rôle d'arbitre déterministe et le LLM le rôle de créateur gastronomique.

```text
 ┌────────────────────────┐
 │   FRONTEND (Client)    │
 │ Vanilla JS / HTML / CSS│
 └───────────┬────────────┘
             │ 1. POST /generate-ideas
             ▼
 ┌────────────────────────┐      2. Prompt avec      ┌────────────────────────┐
 │   SERVER FLASK (App)   │ ───────────────────────> │    LLM GROQ (Llama)    │
 │                        │ <─────────────────────── │   Génération des 3     │
 └───────────┬────────────┘      3. Réponses JSON    │        Idées               │
             │                                       └────────────────────────┘
             │ 4. Choix d'une idée par l'utilisateur
             ▼
 ┌────────────────────────┐      5. Master Prompt    ┌────────────────────────┐
 │   SERVER FLASK (App)   │ ───────────────────────> │    LLM GROQ (Llama)    │
 │   + Validation JSON    │ <─────────────────────── │  Génération 4 Variantes│
 └───────────┬────────────┘      6. JSON Recettes    └────────────────────────┘
             │
             │ 7. Validation de la structure JSON (4 variantes) + repli propre
             │ 8. Macros : estimations du LLM (la base SQLite sert à l'autocomplétion)
             ▼
 ┌────────────────────────┐
 │   RENDU FICHE RECETTE  │
 └────────────────────────┘
```

---

## 📂 Structure du Projet

```text
.
├── index.html, main.js, style.css                 # Front (GitHub Pages)
├── inventory.js, settings.js, history.js          # Suggestions, paramètres/exclusions, historique
├── import.js                                      # Import d'une recette depuis un lien, un texte ou une vidéo
├── .github/workflows/deploy.yml                   # CI : déploiement + maintenance PythonAnywhere
└── Gourmet/                                       # Back (PythonAnywhere)
    ├── app.py              # API Flask (Groq + SQLite)
    ├── importer.py         # Import de recettes : TikTok, Instagram, YouTube, articles (bibliothèque standard)
    ├── database.py         # (Re)construit legourmet.db
    ├── legourmet.db        # ≈ 95 ingrédients (nom, catégorie, kcal)
    ├── requirements.txt
    └── .env.example        # variables d'environnement à copier dans .env
```

---

## 🔌 Documentation de l'API REST

| Méthode | Route | Rôle |
|---|---|---|
| `GET` | `/` | Santé du service (`{"status": "ok"}`) |
| `GET` | `/api/ingredients?q=riz` | Autocomplétion (≥ 2 caractères, 8 résultats max) |
| `POST` | `/generate-ideas` | Phase 1 : renvoie `{"ideas": [{"title", "description"}]}` (3 idées) |
| `POST` | `/generate-recipe` | Phase 2 : renvoie les 4 variantes `original`, `healthy`, `protein`, `gourmand` |
| `POST` | `/adjust-recipe` | `{instruction, variant_key, recipe, equipment, exclusions}` → `{"recipe": …}` (version modifiée selon une phrase) |
| `POST` | `/import-recipe` | `{url, text, listen}` en JSON, ou formulaire avec un fichier `media` → `{"recipe", "source", "warnings"}` ; `422 {"error", "code", "can_upload"}` si rien d'exploitable |
| `POST` | `/regenerate-variant` | `{variant_key, idea_title, previous_title, base_recipe, equipment, exclusions}` → `{"recipe": …}` (nouvelle version différente de la précédente) |

Les deux routes `POST` acceptent le même corps JSON : `simple_prompt`, `ingredients`, `equipment`, `fusion`, `risk`, `time`, `dish_type` (Salé/Sucré), `diet_profile`, `cooking_style`, `chef_instruction_directive`, et `selected_idea` pour `/generate-recipe`. `/generate-ideas` accepte en plus `avoid_titles` (liste de titres déjà proposés, 12 maximum). Toutes les routes de génération acceptent `exclusions` : `{allergies, dislikes, likes, allergy_rules}` (`allergy_rules` : mots-clés par allergène, pour la vérification serveur). Le « moment du repas » (Entrée/Plat/Dessert) voyage dans `chef_instruction_directive`.

**Modèle :** `openai/gpt-oss-120b` par défaut (variable `GROQ_MODEL` du `.env` pour en changer). Si l'IA échoue ou répond hors format, `/generate-recipe` et `/generate-ideas` renvoient `500` `{"error": ...}` et le site propose de réessayer. Pas de limite de requêtes côté serveur : la limite Groq de ton compte s'applique.

---

## 🚀 Installation & Lancement Local

```bash
cd Gourmet
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # puis renseigner GROQ_API_KEY
python app.py               # API sur http://127.0.0.1:5000
```

Pour le front, servir le dossier racine (`python -m http.server 5500`) et pointer `BACKEND_URL` (en haut de `inventory.js`) vers `http://127.0.0.1:5000`. Le serveur accepte toutes les origines (CORS ouvert).

`python database.py` reconstruit la base depuis la liste d'ingrédients du script (optionnel : `legourmet.db` est déjà fourni).

---

## ⚙️ Déploiement & CI/CD (GitHub Actions)

Le workflow `deploy.yml` s'exécute à chaque push sur `main` et chaque lundi à minuit (UTC) :

1. publie le front sur la branche `gh-pages` ;
2. prolonge l'application PythonAnywhere de 30 jours ;
3. recharge le serveur PythonAnywhere.

Secrets GitHub requis : `PA_USER`, `PA_DOMAIN`, `PA_API_TOKEN`. Le workflow ne met **pas** à jour le code du serveur : après un changement dans `Gourmet/`, récupérer la nouvelle version sur PythonAnywhere (par exemple `git pull`), puis la CI se charge du rechargement.

---

## 🎨 Design System & Thèmes

- **Deux thèmes** (sombre par défaut, clair) pilotés par l'attribut `data-theme` sur `<html>`, via des variables CSS dans `style.css`.
- **Variables principales** : `--bg-main`, `--panel-bg`, `--card-bg`, `--text-light`, `--text-muted`, `--border-glass`, ainsi que les couleurs d'accent `--accent`, `--healthy-color`, `--fat-color`, `--protein-color`.
- **Typographies** : Poppins (titres) et Inter (texte), chargées depuis Google Fonts.
- **Style** : panneaux « verre dépoli » (classe `glass`) sur fond sombre ou clair.

---

## 📜 Licence

Ce projet est distribué sous la licence [PolyForm Noncommercial 1.0.0](LICENSE) : utilisation, modification et partage libres pour tout **usage non commercial**.

**Usage commercial : contacte-moi pour une licence séparée** — [Funappi](https://github.com/funappi).
