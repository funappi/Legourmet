// ==========================================================================
// THÈME : une couleur (néon rose par défaut, émeraude, océan, lavande, agrume) × sombre / clair.
// Les valeurs sont posées dans <head> avant l'affichage ; ici on gère le choix dans Préférences.
// ==========================================================================
const Theme = (() => {
    const root = document.documentElement;
    const COLORS = [
        { id: "rose", label: "Néon rose", dot: "#f43f5e" },
        { id: "emeraude", label: "Émeraude", dot: "#10b981" },
        { id: "ocean", label: "Océan", dot: "#3b82f6" },
        { id: "lavande", label: "Lavande", dot: "#a855f7" },
        { id: "agrume", label: "Agrume", dot: "#f97316" }
    ];
    const MODES = [{ id: "dark", label: "🌙 Sombre" }, { id: "light", label: "☀️ Clair" }];

    const color = () => root.dataset.accent || "rose";
    const mode = () => (root.dataset.theme === "light" ? "light" : "dark");

    // Barre d'état du téléphone assortie au fond
    function syncMeta() {
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) meta.content = getComputedStyle(root).getPropertyValue("--bg-main").trim() || "#0f1115";
    }

    function setColor(id) {
        if (id === "rose") delete root.dataset.accent; else root.dataset.accent = id;
        try { id === "rose" ? localStorage.removeItem("lg_accent") : localStorage.setItem("lg_accent", id); } catch (e) {}
        render(); syncMeta();
    }

    function setMode(id) {
        root.dataset.theme = id;
        try { localStorage.setItem("lg_theme", id); } catch (e) {}
        render(); syncMeta();
    }

    function render() {
        const sw = document.getElementById("pref-theme-color");
        if (sw) {
            sw.innerHTML = "";
            COLORS.forEach(c => {
                const b = document.createElement("button");
                b.type = "button";
                b.className = "theme-swatch";
                b.setAttribute("aria-pressed", String(color() === c.id));
                b.innerHTML = `<span class="theme-dot" style="--dot-a:${c.dot};--dot-bg:${mode() === "light" ? "#f8fafc" : "#11141a"}"></span>${c.label}`;
                b.addEventListener("click", () => setColor(c.id));
                sw.appendChild(b);
            });
        }
        const md = document.getElementById("pref-theme-mode");
        if (md) {
            md.innerHTML = "";
            MODES.forEach(m => {
                const b = document.createElement("button");
                b.type = "button";
                b.className = "chip" + (mode() === m.id ? " active" : "");
                b.setAttribute("aria-pressed", String(mode() === m.id));
                b.textContent = m.label;
                b.addEventListener("click", () => setMode(m.id));
                md.appendChild(b);
            });
        }
    }

    function init() {
        render();
        syncMeta();
        // Le bouton « Alterner le thème » du panneau change aussi la luminosité
        window.addEventListener("lg:theme-changed", () => { render(); syncMeta(); });
    }

    return { init, setColor, setMode };
})();
