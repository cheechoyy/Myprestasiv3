"use strict";

const form = document.querySelector("[data-account-form]");

if (form) {
    const button = form.querySelector('button[type="submit"]');
    const label = button.querySelector("[data-submit-text]");
    const originalLabel = label.textContent;
    const status = form.querySelector("[data-account-status]");
    const capsWarning = form.querySelector("[data-caps-warning]");
    const feedback = form.querySelector("[data-password-feedback]");
    const primary = form.querySelector("[data-password-primary]") || document.getElementById(form.dataset.primaryId);
    const confirmation = form.querySelector("[data-password-confirm]") || document.getElementById(form.dataset.confirmId);
    const toggles = [...form.querySelectorAll("[data-account-toggle]")];
    let submitting = false;

    function describe(input, id) {
        const ids = new Set((input.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean));
        ids.add(id);
        input.setAttribute("aria-describedby", [...ids].join(" "));
    }

    function setVisibility(toggle, input, visible) {
        input.type = visible ? "text" : "password";
        toggle.setAttribute("aria-label", visible ? toggle.dataset.hide : toggle.dataset.show);
        toggle.querySelector("[data-eye]").toggleAttribute("hidden", visible);
        toggle.querySelector("[data-eye-off]").toggleAttribute("hidden", !visible);
    }

    for (const toggle of toggles) {
        const input = document.getElementById(toggle.getAttribute("aria-controls"));
        if (!input || input.form !== form) continue;
        toggle.addEventListener("click", () => setVisibility(toggle, input, input.type === "password"));
        toggle.parentElement.classList.add("is-enhanced");
        toggle.hidden = false;
        if (capsWarning) {
            describe(input, capsWarning.id);
            for (const eventName of ["keydown", "keyup"]) {
                input.addEventListener(eventName, event => {
                    if (typeof event.getModifierState === "function") {
                        capsWarning.hidden = !event.getModifierState("CapsLock");
                    }
                });
            }
            input.addEventListener("blur", () => { capsWarning.hidden = true; });
        }
    }

    if (primary && confirmation && feedback) {
        describe(confirmation, feedback.id);
        const updateMatch = () => {
            const mismatch = Boolean(confirmation.value && primary.value !== confirmation.value);
            feedback.hidden = !mismatch;
            feedback.textContent = mismatch ? feedback.dataset.mismatch : "";
        };
        primary.addEventListener("input", updateMatch);
        confirmation.addEventListener("input", updateMatch);
        confirmation.addEventListener("blur", updateMatch);
    }

    form.addEventListener("submit", event => {
        if (submitting) {
            event.preventDefault();
            return;
        }
        queueMicrotask(() => {
            if (event.defaultPrevented) return;
            submitting = true;
            button.setAttribute("aria-disabled", "true");
            label.textContent = form.dataset.busyLabel;
            status.textContent = form.dataset.busyLabel;
        });
    });

    window.addEventListener("pageshow", () => {
        submitting = false;
        button.removeAttribute("aria-disabled");
        label.textContent = originalLabel;
        status.textContent = "";
        for (const toggle of toggles) {
            const input = document.getElementById(toggle.getAttribute("aria-controls"));
            if (input?.type === "text") setVisibility(toggle, input, false);
        }
    });
}
