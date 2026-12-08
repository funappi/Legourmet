// ==========================================================================
// MODES DE L'APPLI : « create » (création de recette) ou « web » (recette d'internet).
// L'un ou l'autre, jamais les deux (comme le thème). Mode au démarrage : Préférences (« lg_start_mode »).
// L'attribut data-mode est posé dans <head> avant l'affichage ; data-view="home" affiche l'accueil du mode.
// ==========================================================================
const AppMode = (() => {
    const KEY = "lg_start_mode";
    const root = document.documentElement;
    const listeners = [];

    const current = () => (root.dataset.mode === "web" ? "web" : "create");
    const startMode = () => { try { return localStorage.getItem(KEY) === "web" ? "web" : "create"; } catch (e) { return "create"; } };

    function syncSwitch() {
        document.querySelectorAll(".mode-opt").forEach(b => b.setAttribute("aria-checked", String(b.dataset.mode === current())));
    }

    // Change de mode et affiche son accueil. Re-cliquer sur le mode actif ramène aussi à son accueil.
    function set(mode, { home = true } = {}) {
        root.dataset.mode = mode === "web" ? "web" : "create";
        if (home) root.dataset.view = "home";
        syncSwitch();
        document.querySelector(".result-panel")?.scrollTo?.({ top: 0 });
        window.scrollTo?.({ top: 0 });
        listeners.forEach(fn => fn(current()));
    }

    // Appelé quand une recette s'affiche : on quitte l'accueil.
    function leaveHome() { delete root.dataset.view; }

    function renderStartChoice() {
        const box = document.getElementById("pref-start-mode");
        if (!box) return;
        box.innerHTML = "";
        [["create", "🧑‍🍳 Création de recette"], ["web", "🔗 Recette d'internet"]].forEach(([value, label]) => {
            const chip = document.createElement("button");
            chip.type = "button";
            chip.className = "chip";
            chip.dataset.value = value;
            chip.textContent = label;
            const sync = () => { const on = startMode() === value; chip.classList.toggle("active", on); chip.setAttribute("aria-pressed", String(on)); };
            chip.addEventListener("click", () => {
                try { localStorage.setItem(KEY, value); } catch (e) {}
                box.querySelectorAll(".chip").forEach(c => c._sync());
            });
            chip._sync = sync;
            sync();
            box.appendChild(chip);
        });
    }

    function init() {
        document.querySelectorAll(".mode-opt").forEach(b => b.addEventListener("click", () => set(b.dataset.mode)));
        // Flèches gauche / droite dans le sélecteur (groupe de boutons radio)
        document.querySelector(".mode-switch")?.addEventListener("keydown", (e) => {
            if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
            e.preventDefault();
            set(current() === "web" ? "create" : "web");
            document.querySelector(`.mode-opt[data-mode="${current()}"]`)?.focus();
        });
        syncSwitch();
        renderStartChoice();
    }

    return { init, set, current, leaveHome, onChange: (fn) => listeners.push(fn) };
})();

// ==========================================================================
// IMPORT D'UNE RECETTE : lien TikTok / Instagram / YouTube / article, texte collé ou vidéo envoyée.
// Le serveur récupère le texte (ou écoute la vidéo), puis UN appel IA traduit la recette en français,
// la convertit en métrique pour 1 personne. L'affichage suit ensuite les unités choisies dans Préférences.
// Partage direct depuis TikTok / Instagram : voir « share_target » dans manifest.webmanifest (Android, appli installée).
// ==========================================================================
const Importer = (() => {
    const MAX_MEDIA_BYTES = 25 * 1024 * 1024;
    const IMPORT_TIMEOUT_MS = 150000;   // lecture de la page + transcription éventuelle + IA
    const URL_RE = /https?:\/\/[^\s<>"'«»]+/i;
    let LG = null;

    const $ = (id) => document.getElementById(id);
    const firstUrl = (text) => {
        const m = String(text || "").match(URL_RE);
        return m ? m[0].replace(/[.,;:!?)\]}]+$/, "") : "";
    };

    function showError(message, canUpload = false) {
        const box = $("import-error");
        if (!box) return;
        box.textContent = message || "";
        box.classList.toggle("hidden-mode", !message);
        if (canUpload) {
            const more = $("import-more");
            if (more) more.open = true;
        }
    }

    // Ouvre l'accueil du mode Internet, éventuellement pré-rempli.
    function open({ url = "", text = "" } = {}) {
        AppMode.set("web");
        if (url) $("import-url").value = url;
        if (text) { $("import-text").value = text; $("import-more").open = true; }
        showError("");
        if (!url && window.matchMedia?.("(pointer: fine)").matches) setTimeout(() => $("import-url")?.focus(), 50);
    }

    function resetForm() {
        $("import-form")?.reset();
        $("import-listen").checked = true;
        $("import-more").open = false;
        showError("");
    }

    async function submit() {
        let url = $("import-url").value.trim();
        let text = $("import-text").value.trim();
        const file = $("import-media").files?.[0] || null;
        const listen = $("import-listen").checked ? "auto" : "never";

        // Texte de partage collé dans le champ lien (« Regarde ça ! https://vm.tiktok.com/… ») : on garde le lien.
        if (url && !/^https?:\/\//i.test(url)) {
            const found = firstUrl(url);
            if (!found) { showError("Ce lien n'est pas valide : il doit commencer par https://"); return; }
            url = found;
        }
        if (!url && !text && !file) { showError("Colle un lien, un texte ou choisis une vidéo."); return; }
        if (file && file.size > MAX_MEDIA_BYTES) { showError("Cette vidéo dépasse 25 Mo. Raccourcis-la ou envoie seulement le passage de la recette."); return; }
        if (!Settings.apiKey()) { LG.requireApiKey(); return; }
        if (LG.busy()) { showError("Une génération est déjà en cours, réessaie dans un instant."); return; }
        if (!navigator.onLine) { showError("Tu es hors ligne : l'import a besoin d'internet."); return; }
        showError("");

        let body;
        if (file) {
            body = new FormData();
            body.append("url", url);
            body.append("text", text);
            body.append("listen", listen);
            body.append("media", file, file.name || "video.mp4");
        } else {
            body = { url, text, listen };
        }

        LG.setBusy(true);
        try {
            const res = await LG.attemptRequest("import-recipe", body, {
                step: 0, art: true, timeoutMs: IMPORT_TIMEOUT_MS,
                title: file ? "Le chef écoute la vidéo..." : "Le chef lit la recette...",
                validate: (d) => LG.isValidVariant(d?.recipe)
            });
            LG.Loader.hide();
            if (res.cancelled) return;
            if (res.error) {
                if (res.status === 401) { LG.requireApiKey(); return; }
                showError(res.error, !!res.server?.can_upload);
                return;
            }
            const { recipe, source = {}, warnings = [] } = res.data;
            source.warnings = warnings;
            const pack = { original: recipe };
            const context = { hardware: "Libre", complex: "Recette importée", risk: "Fidèle à l'original", origin: "import", source };
            const historyId = LG.RecipeHistory.add({ pack, context });
            resetForm();
            LG.openRecipePack({ pack, context, historyId });
            // On affiche d'abord la recette pour le nombre de personnes de l'original (modifiable ensuite).
            if (source.servings > 1) LG.setPortions(Math.min(source.servings, 12));
        } finally {
            LG.setBusy(false);
        }
    }

    // Arrivée par le menu « Partager » du téléphone (share_target) ou par un lien « index.html?import=… ».
    function handleIncomingShare() {
        let params;
        try { params = new URLSearchParams(location.search); } catch (e) { return; }
        const shared = ["import", "url", "text", "title"].map(k => params.get(k) || "").join(" ").trim();
        if (!shared) return;
        try { history.replaceState(null, "", location.pathname + location.hash); } catch (e) {}
        const url = firstUrl(params.get("url")) || firstUrl(params.get("import")) || firstUrl(params.get("text")) || firstUrl(params.get("title"));
        const leftover = [params.get("title"), params.get("text")].filter(Boolean).join("\n").replace(url, "").trim();
        // Un texte de partage TikTok/Instagram ne contient souvent que le lien et une phrase : on ne le garde que s'il est long.
        open({ url, text: leftover.length > 60 ? leftover : "" });
        if (url && Settings.apiKey()) submit();
    }

    function init(lg) {
        LG = lg;
        // « Importer une autre recette » (sous la source d'une fiche importée)
        document.addEventListener("click", (e) => { if (e.target.closest?.(".rs-again")) open(); });
        $("import-form")?.addEventListener("submit", (e) => { e.preventDefault(); submit(); });
        $("import-media")?.addEventListener("change", (e) => {
            const f = e.target.files?.[0];
            showError(f && f.size > MAX_MEDIA_BYTES ? "Cette vidéo dépasse 25 Mo. Raccourcis-la ou envoie seulement le passage de la recette." : "");
        });
        handleIncomingShare();
    }

    return { init, open };
})();
