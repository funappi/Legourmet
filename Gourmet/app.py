from flask import Flask, request, send_from_directory, Response, g
from flask_cors import CORS
from groq import Groq
import functools
import os
import re
import json
import sqlite3
import sys
import unicodedata
from dotenv import load_dotenv

# Verrouillage du chemin absolu
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
import importer   # import de recettes depuis un lien (TikTok, Instagram, YouTube, blogs)

app = Flask(__name__, static_folder='static')
app.config["MAX_CONTENT_LENGTH"] = 26 * 1024 * 1024   # vidéo envoyée pour transcription : 25 Mo max (limite Whisper)
CORS(app)

@app.after_request
def surface_llm_errors(resp):
    """Clé API refusée (401) ou quota dépassé (429) : on le dit au site au lieu d'une erreur 500 générique."""
    code = g.get("llm_error")
    detail = g.get("llm_detail")
    if resp.status_code >= 500 and (code or detail):
        msg = {401: "Clé API absente ou refusée par Groq.", 429: "Quota Groq atteint."}.get(code, "Génération impossible pour le moment.")
        return json_response({"error": msg, "detail": detail or ""}, code or resp.status_code)
    return resp

@app.errorhandler(413)
def too_large(_e):
    return json_response({"error": "Fichier trop lourd : 25 Mo maximum (limite de la transcription Groq).", "code": "media_too_big"}, 413)

# BYOK : le serveur n'a AUCUNE clé API. Chaque visiteur utilise la sienne (en-tête X-Groq-Key envoyé par le site),
# donc aucun quota du propriétaire n'est consommé par des inconnus.
DB_PATH = os.path.join(BASE_DIR, "legourmet.db")

VARIANTS = ("original", "healthy", "protein", "gourmand")
VARIANT_BRIEFS = {
    "original": "la version originale et authentique du plat",
    "healthy": "une version allégée, saine et riche en micronutriments (moins de sucres et de gras ajoutés, plus de fibres et de légumes)",
    "protein": "une version enrichie en protéines, bâtisseuse de muscle (adaptée au domaine sucré ou salé du plat)",
    "gourmand": "une version généreuse et réconfortante (sauce onctueuse, fromage fondant ou équivalent)",
}
VARIANT_JSON_SHAPE = """{
        "title": "Nom du plat",
        "prep_time": "15", "cook_time": "20", "total_time": "35",
        "nova_score": 2, "kcal_100g": 145,
        "macros": {"proteines": "25g", "lipides": "10g", "glucides": "40g"},
        "ingredients": [{"name": "Riz noir", "qty": 80, "unit": "g"}],
        "steps": ["Étape 1...", "Étape 2..."]
    }"""

# ==========================================
# 🛠️ UTILITAIRES & CONFIGURATION
# ==========================================
def json_response(data, status=200):
    """Force l'encodage UTF-8 pour éviter les problèmes d'accents (les Ã©, Ã¢...)."""
    return Response(
        response=json.dumps(data, ensure_ascii=False),
        status=status,
        mimetype='application/json; charset=utf-8'
    )

# Les modèles gpt-oss de Groq réfléchissent longuement par défaut : « low » divise le temps de réponse.
# Réglable avec la variable d'environnement GROQ_REASONING (low, medium, high ; vide = désactivé).
_REASONING = os.getenv("GROQ_REASONING", "low").strip()
LLM_EXTRA = {"reasoning_effort": _REASONING} if _REASONING and "gpt-oss" in os.getenv("GROQ_MODEL", "openai/gpt-oss-120b") else {}

def ask_llm(prompt):
    """Gère l'appel à l'IA de manière centralisée pour éviter le code dupliqué."""
    try:
        # BYOK : la clé Groq vient du navigateur (Préférences), jamais du serveur.
        user_key = request.headers.get("X-Groq-Key", "").strip()[:200]
        if not user_key:
            g.llm_error = 401
            g.llm_detail = "Aucune clé API reçue."
            return None
        completion = Groq(api_key=user_key).chat.completions.create(
            model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
            messages=[
                {"role": "system", "content": "Tu es un chef cuisinier expert. Tu réponds obligatoirement au format JSON valide."},
                {"role": "user", "content": prompt}
            ],
            response_format={"type": "json_object"},
            temperature=0.25,
            **LLM_EXTRA
        )
        return json.loads(completion.choices[0].message.content)
    except Exception as e:
        print(f"[ERREUR GROQ BRUTE] : {e}")
        g.llm_detail = f"{type(e).__name__}: {e}"[:300]
        status = getattr(e, "status_code", None)
        if status in (401, 403):
            g.llm_error = 401
        elif status == 429:
            g.llm_error = 429
        return None

def clean(value, max_len=300):
    """Texte venant du client : converti en chaîne, tronqué, sans retours chariot."""
    return " ".join(str(value).split())[:max_len]

def _clean_list(value, limit, max_len=40):
    return [clean(x, max_len) for x in (value if isinstance(value, list) else [])[:limit] if isinstance(x, str) and x.strip()]

# ==========================================
# 🥗 PRÉFÉRENCES, ALLERGIES & AVERSIONS (page « Préférences » du site)
# ==========================================
def exclusions_lines(data):
    """Section « PROFIL UTILISATEUR » : exclusions (absolues) et goûts (à privilégier)."""
    ex = data.get("exclusions")
    if not isinstance(ex, dict):
        return []
    allergies = _clean_list(ex.get("allergies"), 20)
    dislikes = _clean_list(ex.get("dislikes"), 40)
    avoid_text = clean(ex.get("avoid_text", ""), 600)
    likes_text = clean(ex.get("likes_text", ""), 600)
    if not (allergies or dislikes or avoid_text or likes_text):
        return []
    lines = ["PROFIL UTILISATEUR (règles PRIORITAIRES, au-dessus de toutes les autres) :"]
    if avoid_text:
        lines.append(
            "  * À ÉVITER, écrit par l'utilisateur avec ses mots (allergies et aversions : respecte-le à la lettre, "
            f"y compris les dérivés et les ingrédients composés) : « {avoid_text} »."
        )
    if likes_text:
        lines.append(
            "  * PRÉFÉRENCES, écrites par l'utilisateur avec ses mots (à privilégier quand c'est cohérent avec le plat, "
            f"sans forcer) : « {likes_text} »."
        )
    if allergies:
        lines.append(
            "  * ALLERGIES : exclusion ABSOLUE, aucun de ces allergènes ni leurs dérivés, même en petite quantité "
            f"(vérifie aussi les ingrédients composés : sauces, bouillons, pâtes, fonds) : {', '.join(allergies)}."
        )
    if dislikes:
        lines.append(
            "  * INGRÉDIENTS INTERDITS (détestés) : ne les mets NI dans les ingrédients, NI dans les étapes, "
            f"NI en garniture ou en option : {', '.join(dislikes)}."
        )
    return lines

def profile_reminder(data):
    """Rappel placé en toute fin de prompt : les modèles respectent mieux la dernière consigne lue."""
    ex = data.get("exclusions")
    if not isinstance(ex, dict):
        return ""
    banned = _clean_list(ex.get("allergies"), 20) + _clean_list(ex.get("dislikes"), 40)
    avoid_text = clean(ex.get("avoid_text", ""), 600)
    if not banned and not avoid_text:
        return ""
    listed = f" Ils ne doivent contenir AUCUN de ces éléments : {', '.join(banned)}." if banned else ""
    written = f" Relis aussi ce que l'utilisateur veut éviter : « {avoid_text} »." if avoid_text else ""
    return "RAPPEL FINAL : avant de répondre, relis ta liste d'ingrédients et tes étapes." + listed + written

def _norm(text):
    text = str(text or "").lower().replace("œ", "oe").replace("æ", "ae")
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", text)).strip()

def _has_term(text, term):
    term = _norm(term)
    return bool(term) and re.search(r"(^|[^a-z0-9])" + re.escape(term).replace(r"\ ", r"[^a-z0-9]+") + r"(s|x)?($|[^a-z0-9])", text) is not None

def forbidden_hits(recipes, data):
    """Éléments interdits repérés dans des recettes (ingrédients ; étapes pour les aversions)."""
    ex = data.get("exclusions")
    if not isinstance(ex, dict):
        return []
    dislikes = _clean_list(ex.get("dislikes"), 40)
    rules = []
    for rule in (ex.get("allergy_rules") if isinstance(ex.get("allergy_rules"), list) else [])[:20]:
        if isinstance(rule, dict):
            rules.append((
                clean(rule.get("label", ""), 40),
                _clean_list(rule.get("keywords"), 80),
                [_norm(x) for x in _clean_list(rule.get("safe"), 30)],
            ))
    hits = []
    for recipe in recipes:
        if not isinstance(recipe, dict):
            continue
        names = [_norm(i.get("name")) for i in recipe.get("ingredients", []) if isinstance(i, dict)]
        steps = _norm(" ".join(x for x in recipe.get("steps", []) if isinstance(x, str)))
        for name in names:
            for label, keywords, safe in rules:
                cleaned = name
                for expr in safe:
                    cleaned = cleaned.replace(expr, " ")
                if any(_has_term(cleaned, k) for k in keywords):
                    hits.append(f"{label} : {name}")
            for d in dislikes:
                if _has_term(name, d):
                    hits.append(f"{d} : {name}")
        for d in dislikes:
            if _has_term(steps, d):
                hits.append(f"{d} (dans les étapes)")
    return sorted(set(hits))

def ask_llm_checked(prompt, data, extract, parse=lambda r: r):
    """Appelle le LLM puis vérifie les exclusions ; en cas d'élément interdit, redemande UNE fois en le nommant.
    `extract` renvoie la liste de recettes à contrôler. Renvoie None si l'IA échoue ou répond hors format.
    Si la 2e réponse est encore fautive, on la renvoie quand même : le site affichera alors son avertissement."""
    def attempt(text):
        raw = ask_llm(text)
        if raw is None:
            return None
        try:
            return parse(raw)
        except (ValueError, KeyError, TypeError) as e:
            print(f"[RÉPONSE IA INVALIDE] : {e}")
            g.llm_detail = f"Réponse IA invalide : {e}"[:300]
            return None

    result = attempt(prompt)
    if result is None:
        return None
    hits = forbidden_hits(extract(result), data)
    if not hits:
        return result
    print(f"[EXCLUSIONS NON RESPECTÉES, nouvelle tentative] : {hits}")
    retry = (
        prompt
        + "\n\n    ERREUR DANS TA RÉPONSE PRÉCÉDENTE : elle contenait des éléments INTERDITS ("
        + "; ".join(hits[:8])
        + "). Refais la réponse complète en remplaçant ces éléments par des alternatives sûres, "
        + "et en respectant strictement le même format JSON."
    )
    second = attempt(retry)
    return second if second is not None else result

def avoid_clause(data):
    """Titres déjà proposés (bouton « Essaie encore » du site) : on demande d'autres plats."""
    avoid = data.get("avoid_titles", [])
    if not isinstance(avoid, list):
        return ""
    titles = [clean(t, 80) for t in avoid[:12] if isinstance(t, str) and t.strip()]
    return f"- IDÉES DÉJÀ PROPOSÉES, À NE PAS REDONNER (propose 3 plats différents) : {', '.join(titles)}." if titles else ""

def validate_pack(pack):
    """Vérifie que les 4 variantes existent avec la structure attendue par le site."""
    if not isinstance(pack, dict):
        raise ValueError("réponse non-objet")
    for key in VARIANTS:
        v = pack.get(key)
        if not isinstance(v, dict):
            raise ValueError(f"variante manquante : {key}")
        if not isinstance(v.get("ingredients"), list) or not isinstance(v.get("steps"), list):
            raise ValueError(f"structure invalide pour : {key}")
    return pack

# ==========================================
# 🔥 KCAL CALCULÉES (table `ingredients` de la base, calories pour 100 g)
# ==========================================
_GRAMS_PER_UNIT = {"g": 1, "mg": 0.001, "kg": 1000, "ml": 1, "cl": 10, "dl": 100, "l": 1000,
                   "c.a.s": 15, "cas": 15, "c.a.c": 5, "cac": 5}
_ZERO_KCAL = {"sel", "poivre", "eau", "glacons", "glace", "bicarbonate", "vinaigre blanc"}

@functools.lru_cache(maxsize=1)
def _kcal_table():
    """[(nom normalisé, kcal/100 g)], le plus long nom d'abord (« huile d olive » avant « huile »)."""
    try:
        with sqlite3.connect(DB_PATH) as conn:
            rows = conn.execute("SELECT nom, calories FROM ingredients").fetchall()
    except Exception as e:
        print(f"[KCAL] base illisible : {e}")
        return ()
    table = {}
    for nom, cal in rows:
        key = _norm(nom)
        if key and key not in table:
            table[key] = cal
    return tuple(sorted(table.items(), key=lambda kv: -len(kv[0])))

def estimate_kcal(ingredients):
    """Calories PAR PERSONNE d'après la base. Renvoie None si rien n'est reconnu.
    `matched` / `counted` : combien d'ingrédients (hors sel, eau, poivre) ont pu être chiffrés."""
    table = _kcal_table()
    if not table:
        return None
    total, matched, counted = 0.0, 0, 0
    for item in ingredients:
        name = _norm(item.get("name"))
        if not name or name in _ZERO_KCAL:
            continue
        counted += 1
        unit = _norm(item.get("unit")).replace(" ", "")
        per_unit = _GRAMS_PER_UNIT.get(unit)
        if per_unit is None or not item.get("qty"):
            continue
        for key, cal in table:
            if _has_term(name, key):
                total += float(item["qty"]) * per_unit * cal / 100
                matched += 1
                break
    if not matched:
        return None
    return {"per_portion": int(round(total / 5.0) * 5), "matched": matched, "counted": counted}

def sanitize_variant(value, need_steps=True):
    """Nettoie une recette (venant du site ou de l'IA) : types, longueurs, clés attendues par le site."""
    if not isinstance(value, dict):
        raise ValueError("recette non-objet")
    ingredients = []
    raw_ingredients = value.get("ingredients")
    for item in (raw_ingredients if isinstance(raw_ingredients, list) else [])[:40]:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        try:
            qty = float(item.get("qty", 0))
        except (TypeError, ValueError):
            qty = 0
        qty = int(qty) if qty == int(qty) else round(qty, 1)
        ingredients.append({"name": clean(item["name"], 80), "qty": qty, "unit": clean(item.get("unit", ""), 20)})
    raw_steps = value.get("steps")
    steps = [clean(x, 500) for x in (raw_steps if isinstance(raw_steps, list) else [])[:30] if isinstance(x, str) and x.strip()]
    if not ingredients or (need_steps and not steps):
        raise ValueError("structure invalide")
    macros = value.get("macros") if isinstance(value.get("macros"), dict) else {}
    try:
        nova = max(0, min(4, int(value.get("nova_score", 0))))
    except (TypeError, ValueError):
        nova = 0
    out = {
        "title": clean(value.get("title", "Recette"), 120) or "Recette",
        "prep_time": clean(value.get("prep_time", "0"), 6),
        "cook_time": clean(value.get("cook_time", "0"), 6),
        "total_time": clean(value.get("total_time", "0"), 6),
        "nova_score": nova,
        "macros": {k: clean(macros.get(k, "--"), 10) for k in ("proteines", "lipides", "glucides")},
        "ingredients": ingredients,
        "steps": steps,
    }
    try:
        out["kcal_100g"] = round(float(value["kcal_100g"]))
    except (KeyError, TypeError, ValueError):
        pass
    try:
        est = estimate_kcal(ingredients)
        if est:
            out["kcal_est"] = est
    except Exception as e:
        print(f"[KCAL] estimation impossible : {e}")
    return out

# ==========================================
# 🌐 ROUTES API
# ==========================================
@app.route('/')
def index():
    return send_from_directory('static', 'index.html')

@functools.lru_cache(maxsize=512)
def _search_cached(query):
    query_smart = query.replace("oe", "œ")
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute(
            "SELECT DISTINCT nom, categorie, calories FROM ingredients WHERE nom LIKE ? OR nom LIKE ? LIMIT 8",
            (f"%{query}%", f"%{query_smart}%")
        )
        return tuple(dict(row) for row in cursor.fetchall())

@app.route('/api/ingredients', methods=['GET'])
def search_ingredients():
    query = request.args.get('q', '').strip().lower()
    if len(query) < 2:
        return json_response([])

    try:
        return json_response(list(_search_cached(query)))
    except Exception as e:
        print(f"Erreur DB: {e}")
        return json_response([])

@app.route('/generate-ideas', methods=['POST'])
def generate_ideas():
    data = request.get_json(silent=True) or {}

    simple_prompt = data.get('simple_prompt', 'Repas surprise')
    ingredients_list = data.get('ingredients', [])
    fusion = data.get('fusion', 'Auto_FoodPairing')
    diet = data.get('diet_profile', 'Aucun')
    cooking_style = data.get('cooking_style', 'Libre')
    dish_type = data.get('dish_type', 'Salé')
    risk = data.get('risk', 'Original')
    time_level = data.get('time', 'Amateur')
    equipment = data.get('equipment', [])
    chef_directive = clean(data.get('chef_instruction_directive', ''), 1500)

    constraints = [
        f"RÈGLE D'OR : Ce plat DOIT ABSOLUMENT ÊTRE {dish_type.upper()}.",
        "INTERDICTION D'INVENTER DES MOTS : Utilise un vocabulaire culinaire français strict et existant. Aucun ingrédient imaginaire.",
        "COHÉRENCE CULINAIRE ABSOLUE : Respecte strictement la logique et la physique de la cuisson. Si le matériel exclusif imposé ne correspond pas aux techniques traditionnelles des ingrédients choisis, tu DOIS réinventer la forme du plat ou la méthode de préparation pour que la recette reste 100% réalisable, réaliste et cohérente avec cet équipement précis. Aucune aberration technique n'est tolérée."
    ]

    risk_prompts = {
        "Classique": "STYLE : Ultra-Classique et Traditionnel. AUCUNE excentricité.",
        "Aventure": "STYLE : Avant-gardiste et audacieux. Créativité folle.",
        "Original": "STYLE : Original. Traditionnel mais avec un twist créatif."
    }
    constraints.append(risk_prompts.get(risk, risk_prompts["Original"]))

    # Application stricte de l'équipement dès la génération d'idées
    if equipment and "Auto_FoodPairing" not in equipment:
        constraints.append(f"- MATÉRIEL STRICTEMENT LIMITÉ À : {', '.join(equipment)}. Ne propose AUCUNE idée nécessitant un autre équipement.")

    constraints.append(f"- NIVEAU ET TEMPS DISPONIBLE : {time_level}.")

    if simple_prompt and simple_prompt != "Repas surprise": constraints.append(f"- INSPIRATION REQUISE : '{simple_prompt}'")
    if ingredients_list and "Auto_FoodPairing" not in ingredients_list: constraints.append(f"- INGRÉDIENTS CIBLES : {', '.join(ingredients_list)}")
    if fusion and fusion != "Auto_FoodPairing": constraints.append(f"- INFLUENCE CULTURELLE : {fusion}")
    if diet and diet != "Aucun": constraints.append(f"- RÉGIME STRICT : {diet}. INTERDICTION d'utiliser des aliments contraires.")
    if cooking_style and cooking_style != "Libre": constraints.append(f"- MODE DE CUISSON : {cooking_style}")
    constraints.extend(exclusions_lines(data))
    if avoid_clause(data): constraints.append(avoid_clause(data))

    prompt = f"""Tu es une Intelligence Artificielle Culinaire Experte. Tu dois proposer 3 idées de plats.
    VOICI LES CONTRAINTES ABSOLUES :
    {chr(10).join(constraints)}

    DIRECTIVE GLOBALE DU CHEF :
    {chef_directive}

    {profile_reminder(data)}

    Propose EXACTEMENT 3 titres différents respectant 100% des contraintes. Rédige dans un français PARFAIT.
    Renvoie UNIQUEMENT un JSON avec cette structure :
    {{ "ideas": [ {{"title": "Nom 1", "description": "Desc 1"}}, ... ] }}"""

    response = ask_llm(prompt)
    return json_response(response) if response else json_response({"error": "Erreur serveur"}, 500)

@app.route('/generate-recipe', methods=['POST'])
def generate_recipe():
    data = request.get_json(silent=True) or {}

    selected_idea = data.get('selected_idea', 'Un plat surprise')
    equipment = data.get('equipment', [])
    risk = data.get('risk', 'Original')
    time_level = data.get('time', 'Amateur')
    ingredients_list = data.get('ingredients', [])
    diet = data.get('diet_profile', 'Aucun')
    cooking_style = data.get('cooking_style', 'Libre')
    fusion = data.get('fusion', 'Auto_FoodPairing')
    dish_type = data.get('dish_type', 'Salé')
    chef_directive = clean(data.get('chef_instruction_directive', ''), 1500)

    personas = {
        "Classique": ("une Grand-mère experte en recettes familiales.", "AUDACE : TRÈS CLASSIQUE. Zéro ingrédient bizarre."),
        "Aventure": ("un Chef Alchimiste 3 étoiles Michelin audacieux.", "AUDACE : AVENTURE EXTRÊME. Surprends-moi."),
        "Original": ("un Chef de bistronomie moderne.", "AUDACE : ORIGINAL. Classique avec un twist.")
    }
    persona, risk_clause = personas.get(risk, personas["Original"])

    equip_clause = f"Matériel EXCLUSIF : {', '.join(equipment)}. N'utilise RIEN d'autre." if equipment and "Auto_FoodPairing" not in equipment else "Matériel : Libre."

    # 🚀 NOUVEAUTÉ : GÉNÉRATION DYNAMIQUE DES VARIANTES SELON LE TYPE DE PLAT
    if dish_type.lower() == "sucré":
        variantes_clause = """-> Pour HEALTHY : Réduis drastiquement le sucre blanc et le gras. Utilise du miel, sirop d'agave, de la compote pour remplacer le beurre, ou ajoute des fruits frais. INTERDICTION ABSOLUE D'AJOUTER DU SEL, DE LA VIANDE, OU TOUT INGRÉDIENT SALÉ.
      -> Pour PROTEIN : Ajoute des sources de protéines cohérentes avec un dessert (ex: skyr, fromage blanc, œufs, poudre de protéine/whey, beurre de cacahuète, purée d'amande). INTERDICTION ABSOLUE DE METTRE DE LA VIANDE OU DU SEL.
      -> Pour GOURMAND : Fais dans l'excès sucré (ex: double ration de chocolat, ajout de caramel, mascarpone, chantilly, praliné, beurre). INTERDICTION ABSOLUE D'AJOUTER DU SEL OU DES INGRÉDIENTS SALÉS."""
    else:
        variantes_clause = """-> Pour HEALTHY : Utilise de vrais substituts naturels (ex: viande blanche, fromage blanc, crème végétale, ajout de légumes) ou réduis les quantités de gras. Ne te contente pas de mettre "Light" dans le titre.
      -> Pour PROTEIN : Ajoute de VRAIES sources de protéines (ex: oeufs, poulet, dinde, tofu, lentilles, skyr).
      -> Pour GOURMAND : Ajoute de vrais ingrédients riches (ex: lardons, crème entière, double ration d'un vrai fromage classique, beurre)."""

    exclusions_block = "\n    ".join(exclusions_lines(data))

    prompt = f"""Tu es {persona} Le client a validé cette idée : "{selected_idea}". (Type : {dish_type.upper()}).
    Décline ce plat en 4 versions (original, healthy, protein, gourmand).

    RÈGLES INTRANSIGEANTES :
    - {risk_clause}
    - Complexité : {time_level}
    - {equip_clause}
    - COHÉRENCE CULINAIRE ABSOLUE : Respecte strictement la logique et la physique de la cuisson. Si le matériel exclusif imposé ne correspond pas aux techniques traditionnelles des ingrédients choisis, tu DOIS réinventer la forme du plat ou la méthode de préparation pour que la recette reste 100% réalisable, réaliste et cohérente avec cet équipement précis. Aucune aberration technique n'est tolérée.
    - INTERDICTION D'INVENTER DES MOTS : Utilise un vocabulaire culinaire français strict et existant.
    - GESTION DES VARIANTES (CRUCIAL) : Il est STRICTEMENT INTERDIT d'inventer des adjectifs magiques pour faire correspondre un ingrédient à une variante (ex: ne dis JAMAIS "Bolognaise protéique", "Comté épaissi", "Fromage maigre", ou "Baguette croustillante"). Garde le vrai nom brut de l'ingrédient.
    {variantes_clause}
    {f'- RÉGIME STRICT : {diet}.' if diet != "Aucun" else ''}
    {f'- CUISSON : {cooking_style}.' if cooking_style != "Libre" else ''}
    {f'- BASE OBLIGATOIRE : {", ".join(ingredients_list)}.' if ingredients_list and "Auto_FoodPairing" not in ingredients_list else ''}
    {f'- ADN CULTUREL : {fusion}.' if fusion != "Auto_FoodPairing" else ''}
    {f'- DIRECTIVE DU CHEF : {chef_directive}' if chef_directive else ''}
    {exclusions_block}

    {profile_reminder(data)}

    FORMATAGE JSON OBLIGATOIRE (6-10 étapes détaillées, sans sauces vagues, portion 1 personne, français parfait) :
    - RÈGLE DES UNITÉS : N'utilise JAMAIS l'abréviation "u". Pour un ingrédient entier, utilise "pièce" ou convertis en une unité. Utilise uniquement "g", "mg", "ml", "cl", "c.à.s", "c.à.c" ou "pincée".
    {{
        "original": {{
            "title": "Titre", "prep_time": "20", "cook_time": "25", "total_time": "45",
            "nova_score": 2, "kcal_100g": 145, "macros": {{"proteines": "25g", "lipides": "10g", "glucides": "40g"}},
            "ingredients": [ {{"name": "Nom", "qty": 150, "unit": "g"}} ],
            "steps": ["Étape 1...", "Étape 2..."]
        }},
        "healthy": {{ ... }}, "protein": {{ ... }}, "gourmand": {{ ... }}
    }}"""

    response = ask_llm_checked(prompt, data, extract=lambda pack: [pack[k] for k in VARIANTS], parse=validate_pack)
    return json_response(response) if response else json_response({"error": "Erreur serveur"}, 500)

@app.route('/adjust-recipe', methods=['POST'])
def adjust_recipe():
    """Réécrit UNE version de recette selon une consigne (« sans four », « moins épicé »…)."""
    data = request.get_json(silent=True) or {}
    instruction = clean(data.get("instruction", ""), 400)
    if len(instruction) < 2:
        return json_response({"error": "Consigne vide."}, 400)
    try:
        recipe = sanitize_variant(data.get("recipe"))
    except ValueError:
        return json_response({"error": "Recette invalide."}, 400)

    equipment = data.get("equipment", [])
    equip_clause = f"Matériel EXCLUSIF : {', '.join(clean(e, 40) for e in equipment[:10])}." if isinstance(equipment, list) and equipment and "Auto_FoodPairing" not in equipment else "Matériel : Libre."
    prompt = f"""Tu es un Chef Alchimiste Étoilé. Voici une recette au format JSON (quantités pour 1 personne) :
    {json.dumps(recipe, ensure_ascii=False)}

    CONSIGNE DE L'UTILISATEUR : « {instruction} »

    Réécris la recette COMPLÈTE en appliquant cette consigne, en gardant l'esprit du plat, en français.
    CONTRAINTES :
    - {equip_clause}
    - INTERDICTION D'INVENTER DES MOTS : vocabulaire culinaire français strict et existant.
    - Les quantités des ingrédients restent pour 1 PERSONNE (le site les multiplie selon le nombre de personnes).
    - Mets à jour le titre si la consigne change le plat, les temps, le score NOVA et les macros (estimations).
    {chr(10).join("    " + l for l in exclusions_lines(data)).strip()}
    {profile_reminder(data)}

    Renvoie UNIQUEMENT un objet JSON brut de cette forme, sans texte autour :
    {VARIANT_JSON_SHAPE}"""

    result = ask_llm_checked(prompt, data, extract=lambda r: [r], parse=sanitize_variant)
    return json_response({"recipe": result}) if result else json_response({"error": "Ajustement impossible pour le moment."}, 500)

@app.route('/regenerate-variant', methods=['POST'])
def regenerate_variant():
    """Refait UNE version (original, healthy, protein, gourmand) sans toucher aux trois autres."""
    data = request.get_json(silent=True) or {}
    key = clean(data.get("variant_key", ""), 20)
    if key not in VARIANTS:
        return json_response({"error": "Version inconnue."}, 400)
    idea = clean(data.get("idea_title", ""), 120)
    previous = clean(data.get("previous_title", ""), 120)
    base = None
    if data.get("base_recipe"):
        try:
            base = sanitize_variant(data.get("base_recipe"))
        except ValueError:
            base = None

    base_clause = (
        f"Pars de cette recette de base (JSON, quantités pour 1 personne) et décline-la :\n    {json.dumps(base, ensure_ascii=False)}"
        if base else f"Le plat de départ est : {idea or 'au choix du chef'}."
    )
    equipment = data.get("equipment", [])
    equip_clause = f"Matériel EXCLUSIF : {', '.join(clean(e, 40) for e in equipment[:10])}." if isinstance(equipment, list) and equipment and "Auto_FoodPairing" not in equipment else "Matériel : Libre."
    prompt = f"""Tu es un Chef Alchimiste Étoilé. {base_clause}

    Crée {VARIANT_BRIEFS[key]}.
    Cette version doit être DIFFÉRENTE de la précédente, intitulée « {previous or 'inconnue'} » : change l'approche, les accompagnements ou la technique, tout en restant fidèle au plat de départ.
    CONTRAINTES :
    - {equip_clause}
    - INTERDICTION D'INVENTER DES MOTS : vocabulaire culinaire français strict et existant.
    - GESTION DES VARIANTES : garde le vrai nom brut des ingrédients (jamais d'adjectifs magiques du type « Fromage maigre »).
    - Rédige en français, quantités pour 1 PERSONNE. N'utilise JAMAIS l'abréviation "u" (écris "pièce"). Unités admises : "g", "mg", "ml", "cl", "c.à.s", "c.à.c", "pincée", "pièce".
    {chr(10).join("    " + l for l in exclusions_lines(data)).strip()}
    {profile_reminder(data)}

    Renvoie UNIQUEMENT un objet JSON brut de cette forme, sans texte autour :
    {VARIANT_JSON_SHAPE}"""

    result = ask_llm_checked(prompt, data, extract=lambda r: [r], parse=sanitize_variant)
    return json_response({"recipe": result}) if result else json_response({"error": "Régénération impossible pour le moment."}, 500)

@app.route('/generate-meal', methods=['POST'])
def generate_meal():
    """UN seul plat (version Original) pour un repas du planning ou un service d'un menu.
    Une seule génération à la fois : ménage le quota du plan gratuit de Groq. Les autres versions se demandent à la carte."""
    data = request.get_json(silent=True) or {}
    course = data.get("course") if data.get("course") in ("Entrée", "Plat", "Dessert") else "Plat"
    slot = clean(data.get("slot", ""), 40)
    avoid = _clean_list(data.get("avoid_titles"), 60, 90)
    menu_titles = _clean_list(data.get("menu_titles"), 4, 90)
    equipment = data.get("equipment", [])
    equip_clause = f"Matériel EXCLUSIF : {', '.join(clean(e, 40) for e in equipment[:10])}." if isinstance(equipment, list) and equipment and "Auto_FoodPairing" not in equipment else "Matériel : Libre."
    briefs = {
        "Entrée": "une entrée légère et raffinée qui ouvre le repas (jamais un plat principal)",
        "Plat": "un plat principal complet et rassasiant",
        "Dessert": "un dessert (domaine sucré uniquement)",
    }
    diet = clean(data.get("diet_profile", "Aucun"), 40)
    time_level = clean(data.get("time", "Amateur"), 30)
    vary = bool(data.get("vary", True))
    inspiration = clean(data.get("inspiration", ""), 200)
    dish_title = clean(data.get("dish_title", ""), 120)
    directive = clean(data.get("chef_instruction_directive", ""), 900)
    imposed_clause = f"- PLAT IMPOSÉ : rédige la recette de « {dish_title} ». Le champ title doit reprendre exactement ce nom." if dish_title else ""
    context = (
        f"Tu composes un menu : les autres services sont déjà choisis ({', '.join(menu_titles)}). Ce plat doit s'accorder avec eux sans répéter leur ingrédient principal."
        if menu_titles else f"Tu prépares le planning de la semaine d'une famille. Repas concerné : {slot or 'un repas'}."
    )
    prompt = f"""Tu es un chef de bistronomie. {context} Propose {briefs[course]}.
    RÈGLES :
    - Complexité : {time_level}. {equip_clause}
    - Type : {"SUCRÉ" if course == "Dessert" else "SALÉ"}.
    {f'- RÉGIME STRICT : {diet}.' if diet != "Aucun" else ''}
    {'- VARIÉTÉ : change de cuisine, de protéine principale et de technique par rapport aux plats déjà prévus.' if vary and not menu_titles else ''}
    {imposed_clause}
    {f"- DEMANDE DE L'UTILISATEUR : {inspiration}." if inspiration else ''}
    {f"- À NE PAS REDONNER NI IMITER (déjà prévus ou refusés) : {', '.join(avoid)}." if avoid else ''}
    {f'- DIRECTIVE DU CHEF : {directive}' if directive else ''}
    - INTERDICTION D'INVENTER DES MOTS : vocabulaire culinaire français strict et existant.
    - Rédige en français, 6 à 9 étapes, quantités pour 1 PERSONNE. N'utilise JAMAIS l'abréviation "u" (écris "pièce"). Unités admises : "g", "mg", "ml", "cl", "c.à.s", "c.à.c", "pincée", "pièce".
    {chr(10).join("    " + l for l in exclusions_lines(data)).strip()}
    {profile_reminder(data)}

    Renvoie UNIQUEMENT un objet JSON brut de cette forme, sans texte autour :
    {VARIANT_JSON_SHAPE}"""

    result = ask_llm_checked(prompt, data, extract=lambda r: [r], parse=sanitize_variant)
    return json_response({"recipe": result, "course": course}) if result else json_response({"error": "Génération impossible pour le moment."}, 500)

@app.route('/generate-plan-titles', methods=['POST'])
def generate_plan_titles():
    """UN appel : les titres de tous les plats du planning (les recettes se génèrent ensuite au clic, une par une)."""
    data = request.get_json(silent=True) or {}
    raw_slots = data.get("slots") if isinstance(data.get("slots"), list) else []
    slots = []
    for item in raw_slots[:30]:
        if isinstance(item, dict) and item.get("course") in ("Entrée", "Plat", "Dessert"):
            slots.append({"key": clean(item.get("key", ""), 30), "label": clean(item.get("label", ""), 40), "course": item["course"]})
    if not slots or any(not x["key"] for x in slots):
        return json_response({"error": "Aucun repas demandé."}, 400)
    avoid = _clean_list(data.get("avoid_titles"), 60, 90)
    diet = clean(data.get("diet_profile", "Aucun"), 40)
    time_level = clean(data.get("time", "Amateur"), 30)
    vary = bool(data.get("vary", True))
    directive = clean(data.get("chef_instruction_directive", ""), 900)
    equipment = data.get("equipment", [])
    equip_clause = f"Matériel EXCLUSIF : {', '.join(clean(e, 40) for e in equipment[:10])}." if isinstance(equipment, list) and equipment and "Auto_FoodPairing" not in equipment else "Matériel : libre."
    vary_clause = "- VARIÉTÉ : change de cuisine, de protéine principale et de technique d'un repas à l'autre ; aucun doublon sur la semaine." if vary else ""
    wanted = "\n".join(f'    - clé "{x["key"]}" : {x["label"]} · {x["course"]}' for x in slots)
    prompt = f"""Tu es un chef de bistronomie qui compose le planning de repas d'une famille. Donne UN titre de plat pour CHAQUE ligne ci-dessous.
    LIGNES À REMPLIR :
{wanted}
    RÈGLES :
    - Titres courts et appétissants (60 caractères max), en français, sans description.
    - "Entrée" = entrée légère ; "Plat" = plat principal complet ; "Dessert" = dessert sucré uniquement. Tout le reste est SALÉ.
    - Au sein d'un même repas (même libellé), les services s'accordent (menu cohérent) sans répéter l'ingrédient principal.
    {vary_clause}
    - Complexité : {time_level}. {equip_clause}
    {f'- RÉGIME STRICT : {diet}.' if diet != "Aucun" else ''}
    {f"- À NE PAS REDONNER NI IMITER : {', '.join(avoid)}." if avoid else ''}
    {f'- DIRECTIVE DU CHEF : {directive}' if directive else ''}
    - INTERDICTION D'INVENTER DES MOTS : vocabulaire culinaire français strict et existant.
    {chr(10).join("    " + l for l in exclusions_lines(data)).strip()}
    {profile_reminder(data)}

    Renvoie UNIQUEMENT un objet JSON brut : {{"titles": [{{"key": "clé exacte", "title": "Titre du plat"}}]}} avec exactement {len(slots)} entrées."""

    valid_keys = {x["key"] for x in slots}

    def parse(raw):
        items = raw.get("titles") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            raise ValueError("liste de titres manquante")
        out, seen = [], set()
        for it in items:
            if isinstance(it, dict) and it.get("key") in valid_keys and it["key"] not in seen and clean(it.get("title", ""), 90):
                seen.add(it["key"])
                out.append({"key": it["key"], "title": clean(it["title"], 90)})
        if not out:
            raise ValueError("aucun titre exploitable")
        return out

    result = ask_llm_checked(prompt, data, extract=lambda r: [{"ingredients": [{"name": t["title"]}], "steps": [t["title"]]} for t in r], parse=parse)
    return json_response({"titles": result}) if result else json_response({"error": "Titres impossibles pour le moment."}, 500)

@app.route('/suggest-substitute', methods=['POST'])
def suggest_substitute():
    """Remplace UN ingrédient d'une recette : une suggestion adaptée aux goûts, aversions et allergies de l'utilisateur."""
    data = request.get_json(silent=True) or {}
    ing = data.get("ingredient") if isinstance(data.get("ingredient"), dict) else {}
    name = clean(ing.get("name", ""), 80)
    if not name:
        return json_response({"error": "Ingrédient manquant."}, 400)
    try:
        qty = float(ing.get("qty", 0))
    except (TypeError, ValueError):
        qty = 0
    unit = clean(ing.get("unit", ""), 20)
    title = clean(data.get("recipe_title", ""), 120)
    others = _clean_list(data.get("other_ingredients"), 25, 60)
    tried = _clean_list(data.get("already_suggested"), 8, 60)
    diet = clean(data.get("diet_profile", "Aucun"), 40)
    prompt = f"""Tu es un chef. Dans la recette « {title or 'sans titre'} », l'utilisateur veut REMPLACER cet ingrédient : {qty:g} {unit} {name} (quantité pour 1 personne).
    Propose UN seul substitut réaliste, qui garde l'esprit du plat (texture, saveur, rôle dans la cuisson).
    Autres ingrédients de la recette (le substitut doit s'y accorder, sans doublon inutile) : {', '.join(others) or 'non précisés'}.
    {f'- RÉGIME STRICT : {diet}.' if diet != "Aucun" else ''}
    {f"- DÉJÀ PROPOSÉS, DONNE-EN UN AUTRE : {', '.join(tried)}." if tried else ''}
    - Donne la quantité équivalente pour 1 PERSONNE. Unités admises : "g", "mg", "ml", "cl", "c.à.s", "c.à.c", "pincée", "pièce".
    - "note" : une phrase courte (140 caractères max) qui dit pourquoi ce choix convient et, si besoin, l'ajustement de cuisson.
    {chr(10).join("    " + l for l in exclusions_lines(data)).strip()}
    {profile_reminder(data)}

    Renvoie UNIQUEMENT un objet JSON brut : {{"name": "Nom du substitut", "qty": 100, "unit": "g", "note": "..."}}"""

    def parse(raw):
        if not isinstance(raw, dict) or not clean(raw.get("name", ""), 80):
            raise ValueError("substitut manquant")
        try:
            q = float(raw.get("qty", 0))
        except (TypeError, ValueError):
            q = 0
        if q <= 0:
            raise ValueError("quantité invalide")
        return {
            "name": clean(raw["name"], 80),
            "qty": int(q) if q == int(q) else round(q, 1),
            "unit": clean(raw.get("unit", ""), 20),
            "note": clean(raw.get("note", ""), 160),
        }

    result = ask_llm_checked(prompt, data, extract=lambda r: [{"ingredients": [{"name": r["name"]}], "steps": [r["note"]]}], parse=parse)
    return json_response({"substitute": result}) if result else json_response({"error": "Suggestion impossible pour le moment."}, 500)

# ==========================================
# 🔗 IMPORT D'UNE RECETTE (lien TikTok / Instagram / YouTube / article, texte collé, vidéo envoyée)
# ==========================================
WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
LANG_NAMES = {"en": "de l'anglais", "es": "de l'espagnol", "it": "de l'italien", "de": "de l'allemand", "pt": "du portugais",
              "nl": "du néerlandais", "ko": "du coréen", "ja": "du japonais", "zh": "du chinois", "ar": "de l'arabe",
              "tr": "du turc", "pl": "du polonais", "ru": "du russe", "hi": "de l'hindi", "th": "du thaï", "vi": "du vietnamien"}

def transcribe(data, filename):
    """Transcription Whisper (Groq) avec la clé de l'utilisateur. Renvoie le texte, ou None (g.llm_error renseigné)."""
    user_key = request.headers.get("X-Groq-Key", "").strip()[:200]
    if not user_key:
        g.llm_error, g.llm_detail = 401, "Aucune clé API reçue."
        return None
    try:
        result = Groq(api_key=user_key).audio.transcriptions.create(
            file=(filename or "media.mp4", data), model=WHISPER_MODEL, response_format="json", temperature=0)
        return str(getattr(result, "text", "") or (result.get("text", "") if isinstance(result, dict) else "")).strip()
    except Exception as e:
        print(f"[ERREUR WHISPER] : {e}")
        g.llm_detail = f"Transcription : {type(e).__name__}: {e}"[:300]
        status = getattr(e, "status_code", None)
        g.llm_error = 401 if status in (401, 403) else 429 if status == 429 else None
        return None

def import_prompt(platform, url, content):
    where = f"{importer.PLATFORM_LABELS.get(platform, 'le web')}" + (f" ({url})" if url else "")
    return f"""Tu es un chef cuisinier et traducteur. Voici le contenu BRUT d'une recette trouvée sur {where}.
    Il peut être dans n'importe quelle langue, mal structuré, contenir des hashtags, des emojis, de la publicité,
    des appels à s'abonner ou une transcription orale approximative (fautes, répétitions).

    CONTENU :
    <<<
{content}
    >>>

    TA MISSION : reconstituer FIDÈLEMENT la recette décrite. Ne l'invente pas, ne l'améliore pas, ne remplace aucun ingrédient.
    - TRADUCTION : tout en français naturel, avec les noms d'ingrédients courants en France
      (ex. « heavy cream » → « crème liquide entière », « all-purpose flour » → « farine de blé », « scallions » → « oignons nouveaux »,
      « gochujang » reste « gochujang »). Ignore hashtags, emojis, publicité et texte sans rapport.
    - UNITÉS MÉTRIQUES UNIQUEMENT : solides en "g", liquides en "ml", petites quantités en "c.à.s", "c.à.c" ou "pincée", éléments entiers en "pièce".
      Convertis cups, oz, lb, sticks, tbsp, tsp, « tasses »… (1 cup de farine ≈ 125 g ; de sucre ≈ 200 g ; de riz cru ≈ 190 g ;
      de fromage râpé ≈ 100 g ; de liquide = 240 ml ; 1 stick de beurre = 113 g ; 1 oz = 28 g ; 1 lb = 454 g ; 1 tbsp = 1 c.à.s ; 1 tsp = 1 c.à.c).
      N'écris JAMAIS "u", "cup", "oz", "lb", "tbsp" ni "tsp".
    - TEMPÉRATURES en °C dans les étapes (350 °F → 180 °C ; gas mark 4 → 180 °C).
    - PORTIONS : repère pour combien de personnes est la recette (« serves 4 », « pour 6 », « 12 cookies » = estime les personnes) ;
      si rien n'est dit, estime. Les quantités des ingrédients sont POUR 1 PERSONNE : divise (décimales autorisées, ex. 0.5 pièce).
    - QUANTITÉS ABSENTES de la source : estime des quantités réalistes et mets "quantities_estimated": true.
    - ÉTAPES : 3 à 15 étapes claires et complètes, dans l'ordre, en français, sans emojis.
    - Temps en minutes (estime s'ils manquent). nova_score, kcal_100g et macros (pour 1 personne) : estimations.
    - "tips" : astuces du créateur s'il y en a (3 maximum, phrases courtes en français), sinon [].
    - "source_language" : code ISO de la langue d'origine ("fr", "en", "es", "ko"…).
    - SI LE CONTENU NE CONTIENT PAS DE RECETTE EXPLOITABLE (légende vague, « recette en commentaire », « lien en bio », musique seule…),
      renvoie uniquement : {{"found": false, "reason": "phrase courte en français"}}

    Sinon, renvoie UNIQUEMENT un objet JSON brut de cette forme, sans texte autour :
    {{"found": true, "source_language": "en", "servings": 4, "quantities_estimated": false, "tips": [],
      "title": "Nom du plat en français", "prep_time": "15", "cook_time": "20", "total_time": "35",
      "nova_score": 2, "kcal_100g": 145, "macros": {{"proteines": "25g", "lipides": "10g", "glucides": "40g"}},
      "ingredients": [{{"name": "Farine de blé", "qty": 62.5, "unit": "g"}}],
      "steps": ["Étape 1...", "Étape 2..."]}}"""

_IMPORT_HITS = {}
IMPORT_LIMIT, IMPORT_WINDOW = 20, 600   # 20 imports par adresse et par 10 minutes

def _import_allowed():
    """Limite souple en mémoire (par processus) : freine un usage abusif du serveur comme rebond."""
    import time
    ip = (request.headers.get('X-Forwarded-For', '').split(',')[0].strip() or request.remote_addr or '?')[:64]
    now = time.time()
    hits = [h for h in _IMPORT_HITS.get(ip, []) if now - h < IMPORT_WINDOW]
    if len(hits) >= IMPORT_LIMIT:
        _IMPORT_HITS[ip] = hits
        return False
    hits.append(now)
    _IMPORT_HITS[ip] = hits
    if len(_IMPORT_HITS) > 5000:
        for k in [k for k, v in _IMPORT_HITS.items() if not v or now - v[-1] > IMPORT_WINDOW]:
            _IMPORT_HITS.pop(k, None)
    return True

@app.route('/import-recipe', methods=['POST'])
def import_recipe():
    """Reçoit {url, text, listen} en JSON, ou en formulaire avec un fichier « media » (vidéo/audio à transcrire).
    Un seul appel LLM (+ une transcription Whisper si la recette n'est dite qu'à l'oral)."""
    if request.files or request.form:
        form = request.form
        url, text, listen = form.get("url", ""), form.get("text", ""), form.get("listen", "auto")
        upload = request.files.get("media")
    else:
        data = request.get_json(silent=True) or {}
        url, text, listen = data.get("url", ""), data.get("text", ""), data.get("listen", "auto")
        upload = None
    text = str(text or "")[:20000].strip()
    url = clean(url or importer.first_url(text), 600)
    listen = listen if listen in ("auto", "always", "never") else "auto"
    if url and not importer.valid_url(url):
        return json_response({"error": "Ce lien n'est pas valide.", "code": "bad_url"}, 400)
    if url and not _import_allowed():
        return json_response({"error": "Trop d'imports d'un coup : réessaie dans quelques minutes.", "code": "rate_limited"}, 429)
    if not url and not text and not upload:
        return json_response({"error": "Colle un lien, un texte ou envoie une vidéo.", "code": "empty"}, 400)

    platform = importer.detect_platform(url) if url else "text"
    source = {"url": url, "platform": platform, "author": "", "title": "", "thumbnail": ""}
    parts, warnings = [], []
    fetched_caption, media_hint = "", ""

    # 1. Texte de la source (légende, description, page web)
    if url:
        try:
            if platform == "tiktok":
                info = importer.fetch_tiktok(url)
                fetched_caption = info["caption"]
            elif platform == "instagram":
                info = importer.fetch_instagram(url)
                fetched_caption, media_hint = info["caption"], info.get("video_url", "")
            elif platform == "youtube":
                info = importer.fetch_youtube(url)
                fetched_caption = info["caption"]
            else:
                info = importer.fetch_web(url)
                fetched_caption = info["content"]
                source["structured"] = info.get("structured", False)
            source.update({k: info.get(k, "") for k in ("url", "author", "thumbnail")})
            source["title"] = info.get("title", "")
            if fetched_caption:
                parts.append(("LÉGENDE / DESCRIPTION" if platform in importer.VIDEO_PLATFORMS else "PAGE", fetched_caption))
        except importer.ImportProblem as p:
            if not text and not upload:
                return json_response({"error": p.message, "code": p.code}, p.status)
            warnings.append(p.message)
    if text and text != url:
        parts.append(("TEXTE COLLÉ PAR L'UTILISATEUR", text))

    # 2. Audio (V3) : vidéo envoyée, ou récupérée par le serveur si le texte ne suffit pas
    known = "\n".join(p[1] for p in parts)
    want_audio = bool(upload) or (platform in importer.VIDEO_PLATFORMS and listen != "never"
                                  and (listen == "always" or not importer.looks_like_recipe(known)))
    if want_audio:
        media, filename = None, ""
        if upload:
            media, filename = upload.read(importer.MAX_MEDIA_BYTES + 1), upload.filename or "media.mp4"
            if len(media) > importer.MAX_MEDIA_BYTES:
                return json_response({"error": "Fichier trop lourd : 25 Mo maximum.", "code": "media_too_big"}, 413)
        else:
            try:
                media, filename = importer.download_media(source["url"] or url, media_hint)
            except importer.ImportProblem as p:
                if not parts:
                    return json_response({"error": p.message, "code": p.code, "can_upload": True}, 422)
                warnings.append(p.message)
        if media:
            spoken = transcribe(media, filename)
            if spoken is None:
                if g.get("llm_error") or not parts:   # clé refusée / quota : renvoyé en 401 / 429 par surface_llm_errors
                    return json_response({"error": "Transcription impossible pour le moment.", "detail": g.get("llm_detail", "")}, 500)
                warnings.append("La vidéo n'a pas pu être écoutée : recette lue dans la légende seulement.")
            elif spoken:
                parts.append(("CE QUI EST DIT DANS LA VIDÉO (transcription automatique)", spoken))
                source["transcribed"] = True
            elif not parts:
                return json_response({"error": "Aucune parole n'a été reconnue dans cette vidéo.", "code": "no_speech"}, 422)

    if not parts:
        return json_response({"error": "Rien à lire à cette adresse. Colle le texte de la recette, ou envoie la vidéo.",
                              "code": "no_content", "can_upload": platform in importer.VIDEO_PLATFORMS}, 422)

    content = importer.clip("\n\n".join(f"[{label}]\n{value}" for label, value in parts))

    # 3. UN appel LLM : structure + traduction + unités métriques pour 1 personne
    raw = ask_llm(import_prompt(platform, source["url"], content))
    if raw is None:
        return json_response({"error": "Import impossible pour le moment."}, 500)
    if not isinstance(raw, dict) or raw.get("found") is False:
        reason = clean((raw or {}).get("reason", ""), 200) if isinstance(raw, dict) else ""
        video = platform in importer.VIDEO_PLATFORMS and not source.get("transcribed")
        if video:
            msg = (reason or "Pas de recette dans la légende.") + " Envoie la vidéo pour que le chef l'écoute, ou colle le texte de la recette."
        else:
            msg = reason or "Je n'ai pas trouvé de recette exploitable dans ce contenu."
        return json_response({"error": msg, "code": "no_recipe", "can_upload": video}, 422)
    try:
        recipe = sanitize_variant(raw)
    except ValueError as e:
        g.llm_detail = f"Réponse IA invalide : {e}"
        return json_response({"error": "Le chef n'a pas réussi à mettre cette recette en forme. Réessaie."}, 500)

    try:
        servings = max(1, min(24, int(round(float(raw.get("servings") or 1)))))
    except (TypeError, ValueError):
        servings = 1
    lang = clean(raw.get("source_language", ""), 5).lower()[:2]
    source.update({
        "servings": servings,
        "language": lang,
        "language_name": LANG_NAMES.get(lang, ""),
        "quantities_estimated": bool(raw.get("quantities_estimated")),
        "tips": _clean_list(raw.get("tips"), 3, 200),
    })
    return json_response({"recipe": recipe, "source": source, "warnings": warnings[:3]})

if __name__ == '__main__':
    # Lancement local : le débogueur Flask n'est activé que sur demande (FLASK_DEBUG=1) et l'écoute reste locale.
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1', host=os.environ.get('HOST', '127.0.0.1'))
