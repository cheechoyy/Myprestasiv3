/*
 * MyPrestasi bilingual UI fallback.
 *
 * The Django context processor supplies an exact-match catalogue for the
 * active language.  This runtime upgrades legacy template copy that has not
 * yet been wrapped in {% t %} and also covers strings inserted later by the
 * existing chart/modal JavaScript.  It never touches form values and will
 * only replace an exact known UI phrase, so user/patient data is left intact.
 */
(function () {
    'use strict';

    var catalogNode = document.getElementById('myprestasi-i18n-catalog');
    if (!catalogNode) return;

    var catalog;
    try {
        var binary = window.atob((catalogNode.textContent || '').trim());
        var bytes = new Uint8Array(binary.length);
        for (var i = 0; i < binary.length; i += 1) {
            bytes[i] = binary.charCodeAt(i);
        }
        var jsonText = window.TextDecoder
            ? new TextDecoder('utf-8').decode(bytes)
            : decodeURIComponent(escape(binary));
        catalog = JSON.parse(jsonText);
    } catch (error) {
        return;
    }

    var language = document.documentElement.getAttribute('data-lang') || 'en';
    document.documentElement.lang = language;

    var skipTextTags = {
        SCRIPT: true,
        STYLE: true,
        CODE: true,
        PRE: true,
        TEXTAREA: true
    };
    var translatableAttributes = ['placeholder', 'title', 'aria-label', 'alt'];

    function shouldSkip(node) {
        var element = node.nodeType === 1 ? node : node.parentElement;
        while (element) {
            if (element.hasAttribute && element.hasAttribute('data-i18n-ignore')) return true;
            if (element.tagName && skipTextTags[element.tagName]) return true;
            element = element.parentElement;
        }
        return false;
    }

    // Phrases that embed dynamic values (counts, years, percentages) can never
    // match exactly.  Catalogue entries may therefore use the ``{#}`` marker for
    // a number; the marker is filled back with the values from the live text.
    var NUMBER_MARKER = '{#}';
    var NUMBER_PATTERN = /\d+(?:[.,]\d+)*/g;

    function buildNumberCatalog() {
        var map = {};
        Object.keys(catalog).forEach(function (key) {
            var translated = catalog[key];
            if (typeof translated !== 'string') return;
            if (key.indexOf(NUMBER_MARKER) === -1) return;
            if (translated.indexOf(NUMBER_MARKER) === -1) return;
            map[key] = translated;
        });
        return map;
    }

    var numberCatalog = buildNumberCatalog();

    function fillNumbers(template, numbers) {
        var index = 0;
        return template.replace(/\{#\}/g, function () {
            var value = index < numbers.length ? numbers[index] : '';
            index += 1;
            return value;
        });
    }

    function translateNumbered(value) {
        if (!value || !numberCatalog) return null;
        var numbers = value.match(NUMBER_PATTERN);
        if (!numbers || !numbers.length) return null;
        var template = numberCatalog[value.replace(NUMBER_PATTERN, NUMBER_MARKER)];
        if (!template) return null;
        return fillNumbers(template, numbers);
    }

    function translateValue(value) {
        if (!value) return value;
        if (catalog[value]) return catalog[value];
        var numbered = translateNumbered(value);
        return numbered || value;
    }

    function translateTextNode(node) {
        var text = node.nodeValue;
        if (!text) return;
        var trimmed = text.trim();
        if (!trimmed) return;
        var translated = catalog[trimmed] || translateNumbered(trimmed);
        if (!translated || translated === trimmed) return;
        node.nodeValue = text.replace(trimmed, translated);
    }

    function translateAttributes(element) {
        translatableAttributes.forEach(function (attribute) {
            if (!element.hasAttribute(attribute)) return;
            var value = element.getAttribute(attribute);
            var translated = translateValue(value);
            if (translated !== value) element.setAttribute(attribute, translated);
        });
    }

    function translateTree(root) {
        if (!root || shouldSkip(root)) return;
        if (root.nodeType === 3) {
            translateTextNode(root);
            return;
        }
        if (root.nodeType !== 1 && root.nodeType !== 9) return;

        if (root.nodeType === 1) translateAttributes(root);

        var walker = document.createTreeWalker(
            root,
            NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
            {
                acceptNode: function (node) {
                    return shouldSkip(node)
                        ? NodeFilter.FILTER_REJECT
                        : NodeFilter.FILTER_ACCEPT;
                }
            }
        );
        var current = walker.nextNode();
        while (current) {
            if (current.nodeType === 3) translateTextNode(current);
            else translateAttributes(current);
            current = walker.nextNode();
        }
    }

    translateTree(document.body);

    if (window.MutationObserver) {
        var observer = new MutationObserver(function (mutations) {
            observer.disconnect();
            mutations.forEach(function (mutation) {
                if (mutation.type === 'childList') {
                    mutation.addedNodes.forEach(translateTree);
                } else if (mutation.type === 'attributes') {
                    translateAttributes(mutation.target);
                }
            });
            observer.observe(document.body, {
                childList: true,
                subtree: true,
                attributes: true,
                attributeFilter: translatableAttributes
            });
        });
        observer.observe(document.body, {
            childList: true,
            subtree: true,
            attributes: true,
            attributeFilter: translatableAttributes
        });
    }
}());
