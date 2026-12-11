"use strict";

const form = document.querySelector("[data-login-form]");

if (form) {
    const password = form.querySelector("#password");
    const toggle = form.querySelector("[data-password-toggle]");
    const eye = toggle.querySelector("[data-eye]");
    const eyeOff = toggle.querySelector("[data-eye-off]");
    const caps = form.querySelector("#caps-lock-warning");
    const submit = form.querySelector('button[type="submit"]');
    const submitLabel = submit.querySelector("[data-submit-label]");
    const submitArrow = submit.querySelector("[data-submit-arrow]");
    const spinner = submit.querySelector(".auth-spinner");
    const status = form.querySelector("[data-submit-status]");
    const idleLabel = submitLabel.textContent;
    let submitting = false;

    function setVisibility(visible) {
        password.type = visible ? "text" : "password";
        toggle.setAttribute("aria-label", visible ? "Hide password" : "Show password");
        eye.toggleAttribute("hidden", visible);
        eyeOff.toggleAttribute("hidden", !visible);
    }

    function setSubmitting(busy) {
        submitting = busy;
        submit.setAttribute("aria-disabled", String(busy));
        submitLabel.textContent = busy ? "Signing in…" : idleLabel;
        spinner.hidden = !busy;
        submitArrow.toggleAttribute("hidden", busy);
        status.textContent = busy ? "Signing in…" : "";
    }

    toggle.parentElement.classList.add("is-enhanced");
    toggle.hidden = false;
    toggle.addEventListener("click", () => setVisibility(password.type === "password"));

    function checkCaps(event) {
        if (typeof event.getModifierState === "function") {
            caps.hidden = !event.getModifierState("CapsLock");
        }
    }
    password.addEventListener("keydown", checkCaps);
    password.addEventListener("keyup", checkCaps);
    password.addEventListener("blur", () => { caps.hidden = true; });

    form.addEventListener("submit", event => {
        if (submitting) {
            event.preventDefault();
            return;
        }
        queueMicrotask(() => {
            if (!event.defaultPrevented) setSubmitting(true);
        });
    });

    form.addEventListener("reset", () => {
        setVisibility(false);
        setSubmitting(false);
        caps.hidden = true;
    });

    window.addEventListener("pageshow", () => {
        setVisibility(false);
        setSubmitting(false);
        caps.hidden = true;
    });
}

const carousel = document.querySelector("[data-carousel]");

if (carousel) {
    const slides = [...carousel.querySelectorAll("[data-slide]")];
    const controls = carousel.querySelector("[data-story-controls]");
    const indicators = [...controls.querySelectorAll("[data-slide-to]")];
    const play = controls.querySelector("[data-play]");
    const playIcon = play.querySelector("[data-play-icon]");
    const pauseIcon = play.querySelector("[data-pause-icon]");
    const status = carousel.querySelector("[data-story-status]");
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const card = form?.closest(".auth-card");
    let current = 0;
    let rotating = !reducedMotion.matches && !card?.contains(document.activeElement);
    let hovered = false;
    let timer = 0;

    function show(index, announce = false) {
        current = (index + slides.length) % slides.length;
        for (const [position, slide] of slides.entries()) {
            const active = position === current;
            slide.setAttribute("aria-hidden", String(!active));
            slide.classList.toggle("is-active", active);
        }
        for (const [position, indicator] of indicators.entries()) {
            if (position === current) indicator.setAttribute("aria-current", "true");
            else indicator.removeAttribute("aria-current");
        }
        if (announce) {
            const title = slides[current].querySelector("h2").textContent;
            status.textContent = `Slide ${current + 1} of ${slides.length}. ${title}`;
        }
    }

    function schedule() {
        window.clearTimeout(timer);
        if (!rotating || hovered || document.hidden || card?.contains(document.activeElement)) return;
        timer = window.setTimeout(() => {
            show(current + 1);
            schedule();
        }, 7000);
    }

    function setRotation(enabled) {
        rotating = enabled && !reducedMotion.matches;
        play.hidden = reducedMotion.matches;
        play.setAttribute("aria-label", rotating ? "Pause slideshow" : "Play slideshow");
        playIcon.toggleAttribute("hidden", rotating);
        pauseIcon.toggleAttribute("hidden", !rotating);
        schedule();
    }

    function navigate(index) {
        setRotation(false);
        show(index, true);
    }

    for (const indicator of indicators) {
        indicator.addEventListener("click", () => navigate(Number(indicator.dataset.slideTo)));
    }
    play.addEventListener("click", () => setRotation(!rotating));
    carousel.addEventListener("focusin", event => {
        if (event.target !== play) setRotation(false);
    });
    carousel.addEventListener("pointerenter", event => {
        if (event.pointerType === "mouse") {
            hovered = true;
            schedule();
        }
    });
    carousel.addEventListener("pointerleave", () => {
        hovered = false;
        schedule();
    });
    card?.addEventListener("focusin", () => setRotation(false));
    document.addEventListener("visibilitychange", schedule);
    reducedMotion.addEventListener("change", () => setRotation(false));

    show(0);
    for (const slide of slides) slide.hidden = false;
    controls.hidden = false;
    setRotation(rotating);
}
