"use strict";

for (const section of document.querySelectorAll("[data-switcher]")) {
    const controls = section.querySelector("[data-switch-controls]");
    const buttons = [...controls.querySelectorAll("[data-switch]")];
    const panels = [...section.querySelectorAll("[data-switch-panel]")];

    function select(key, animate = false) {
        for (const button of buttons) {
            button.setAttribute("aria-pressed", String(button.dataset.switch === key));
        }
        for (const panel of panels) {
            const active = panel.dataset.switchPanel === key;
            panel.hidden = !active;
            panel.classList.toggle("just-selected", active && animate);
        }
    }

    controls.addEventListener("click", event => {
        const button = event.target.closest("[data-switch]");
        if (button && button.getAttribute("aria-pressed") !== "true") {
            select(button.dataset.switch, true);
        }
    });

    select(buttons[0].dataset.switch);
    controls.hidden = false;
}

const siteNav = document.querySelector("[data-site-nav]");

if (siteNav) {
    const header = siteNav.closest(".site-header");
    const toggle = siteNav.querySelector("[data-menu-toggle]");
    const menu = siteNav.querySelector("[data-section-menu]");
    const mobile = window.matchMedia("(max-width: 66rem)");
    const links = [...menu.querySelectorAll("a[href^='#']")];
    const destinations = links.map(link => document.querySelector(link.hash));
    let scrollFrame = 0;

    function setMenu(expanded, restoreFocus = false) {
        const open = mobile.matches && expanded;
        if (restoreFocus && mobile.matches) toggle.focus();
        toggle.setAttribute("aria-expanded", String(open));
        toggle.setAttribute("aria-label", open ? "Close section navigation" : "Open section navigation");
        menu.hidden = mobile.matches && !open;
    }

    function updateCurrentSection() {
        scrollFrame = 0;
        let active = null;
        const marker = header.getBoundingClientRect().bottom + 28;
        for (const [index, section] of destinations.entries()) {
            if (section.getBoundingClientRect().top <= marker) active = links[index];
        }
        for (const link of links) {
            if (link === active) link.setAttribute("aria-current", "location");
            else link.removeAttribute("aria-current");
        }
    }

    function scheduleUpdate() {
        if (!scrollFrame) scrollFrame = window.requestAnimationFrame(updateCurrentSection);
    }

    function syncMenu() {
        toggle.hidden = !mobile.matches;
        setMenu(false, menu.contains(document.activeElement));
        scheduleUpdate();
    }

    toggle.addEventListener("click", () => setMenu(toggle.getAttribute("aria-expanded") !== "true"));
    siteNav.addEventListener("keydown", event => {
        if (event.key === "Escape" && toggle.getAttribute("aria-expanded") === "true") {
            event.preventDefault();
            setMenu(false, true);
        }
    });
    for (const link of links) {
        link.addEventListener("click", () => {
            if (mobile.matches) setMenu(false, true);
        });
    }
    const languageForm = siteNav.querySelector(".language-switcher--segments");
    languageForm?.addEventListener("submit", () => {
        const next = languageForm.elements.namedItem("next");
        const fragment = location.hash || links.find(link => link.hasAttribute("aria-current"))?.hash;
        if (!fragment || !document.getElementById(fragment.slice(1))) return;
        const target = new URL(next.value, location.href);
        target.hash = fragment;
        next.value = target.pathname + target.search + target.hash;
    });
    mobile.addEventListener("change", syncMenu);
    window.addEventListener("scroll", scheduleUpdate, { passive: true });
    window.addEventListener("resize", scheduleUpdate);
    window.addEventListener("hashchange", scheduleUpdate);
    header.classList.add("menu-ready");
    syncMenu();
}

const framework = document.querySelector("[data-framework]");

if (framework) {
    const links = [...framework.querySelectorAll("[data-framework-select]")];
    const items = new Map([...framework.querySelectorAll("[data-framework-item]")].map(item => [item.id, item]));
    const preview = framework.querySelector("[data-framework-preview]");
    const stack = preview.querySelector("[data-framework-stack]");
    const overview = stack.querySelector("[data-framework-overview]");
    const status = preview.querySelector("[data-framework-status]");
    const wheel = framework.querySelector(".framework-wheel");
    const directory = framework.querySelector("[data-module-directory]");
    const cards = new Map([["", overview]]);
    const categoryIcons = new Map([...document.querySelectorAll("[data-framework-jump]")].map(link => [
        link.dataset.frameworkJump, link.closest(".pillar-card").querySelector(".icon-tile")
    ]));
    let selected = items.has(location.hash.slice(1)) ? location.hash.slice(1) : "";
    let focused = "";
    let hovered = "";
    let visible = overview;

    function addText(parent, tag, text, className = "") {
        const element = document.createElement(tag);
        if (className) element.className = className;
        element.textContent = text;
        parent.append(element);
    }

    for (const [key, item] of items) {
        const pillar = item.dataset.pillar;
        const pillarKey = "pillar-" + pillar;
        const category = items.get(pillarKey).querySelector("h3").textContent.trim();
        const name = item.querySelector(":scope > a, :scope > h3").textContent.trim();
        const number = key.startsWith("module-") ? key.slice(7).padStart(2, "0") : "";
        const card = document.createElement("article");
        card.className = "framework-preview-card " + pillar;
        card.setAttribute("aria-hidden", "true");
        const icon = categoryIcons.get(pillarKey).cloneNode(true);
        icon.setAttribute("aria-hidden", "true");
        card.append(icon);
        addText(card, "p", number ? `${number} / 10 · ${category}` : "Framework pillar", "eyebrow");
        addText(card, "h3", name);
        addText(card, "p", item.querySelector(":scope > .module-summary").textContent.trim());
        cards.set(key, card);
        stack.append(card);
    }

    function show(announce = false) {
        const key = hovered || focused || selected;
        const pillar = items.get(key)?.dataset.pillar;
        const next = cards.get(key);
        for (const link of links) {
            const value = link.dataset.frameworkSelect;
            link.classList.toggle("is-preview", value === key);
            link.classList.toggle("is-selected", value === selected);
            link.classList.toggle("is-muted", Boolean(pillar && link.dataset.pillar !== pillar));
            if (value === selected) link.setAttribute("aria-current", "true");
            else link.removeAttribute("aria-current");
        }
        if (next !== visible) {
            visible.classList.remove("is-previewing");
            visible.setAttribute("aria-hidden", "true");
            next.removeAttribute("aria-hidden");
            next.classList.add("is-previewing");
            visible = next;
        }
        if (announce) {
            status.textContent = selected
                ? cards.get(selected).querySelector("h3").textContent + " selected."
                : "Framework overview.";
        }
    }

    function commit(key) {
        selected = key;
        hovered = focused = "";
        show(true);
    }

    framework.addEventListener("click", event => {
        const link = event.target.closest("[data-framework-select]");
        if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
            event.preventDefault();
            commit(link.dataset.frameworkSelect);
        }
        if (event.target.closest("[data-framework-reset]")) {
            if (items.has(location.hash.slice(1))) history.replaceState(null, "", location.pathname + location.search);
            commit("");
        }
    });

    framework.addEventListener("keydown", event => {
        const link = event.target.closest("[data-framework-select]");
        if (link && event.key === " ") {
            event.preventDefault();
            commit(link.dataset.frameworkSelect);
        }
    });

    framework.addEventListener("focusin", event => {
        const link = event.target.closest("[data-framework-select]");
        focused = link?.matches(":focus-visible") ? link.dataset.frameworkSelect : "";
        hovered = "";
        show();
    });
    framework.addEventListener("focusout", event => {
        if (event.relatedTarget?.closest("[data-framework-select]")) return;
        focused = "";
        show();
    });

    wheel.addEventListener("pointerover", event => {
        if (event.pointerType !== "mouse") return;
        hovered = event.target.closest("[data-framework-select]")?.dataset.frameworkSelect || "";
        show();
    });
    wheel.addEventListener("pointerleave", () => {
        hovered = "";
        show();
    });

    for (const jump of document.querySelectorAll("[data-framework-jump]")) {
        jump.addEventListener("click", event => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            commit(jump.dataset.frameworkJump);
            const heading = document.querySelector("#framework h2");
            heading.focus({ preventScroll: true });
            heading.scrollIntoView({ block: "start" });
        });
    }

    window.addEventListener("hashchange", () => {
        const key = location.hash.slice(1);
        if (items.has(key)) {
            directory.open = true;
            commit(key);
        }
    });

    directory.open = Boolean(selected);
    preview.hidden = false;
    show();
}

if ("IntersectionObserver" in window && window.matchMedia("(prefers-reduced-motion: no-preference)").matches) {
    const observer = new IntersectionObserver(entries => {
        for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            entry.target.classList.add("seen");
            observer.unobserve(entry.target);
        }
    }, { threshold: 0.12 });

    for (const section of document.querySelectorAll("[data-reveal]")) observer.observe(section);
}
