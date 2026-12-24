(() => {
    const root = document.querySelector('.staff-performance');
    if (!root) return;

    const items = new Map(Array.from(root.querySelectorAll('.road-item'), item => [item.dataset.key, item]));
    const filters = root.querySelector('.road-filters');
    const list = root.querySelector('.road-list');
    const density = root.querySelector('.road-density');
    const picker = root.querySelector('.radar-picker');
    const details = root.querySelector('.radar-details');
    let selected = '';
    let active = '';
    let highlight = () => {};

    function preview(key, showDetails = true) {
        const item = items.get(key);
        if (showDetails && details.dataset.key !== key) {
            details.dataset.key = key;
            details.hidden = !item;
            if (item) details.replaceChildren(item.querySelector('.module-facts').cloneNode(true));
        }
        if (key === active) return;
        items.get(active)?.classList.remove('is-active');
        active = key;
        item?.classList.add('is-active');
        highlight(key);
    }

    function select(key) {
        selected = key;
        picker.value = key;
        for (const [id, item] of items) {
            item.querySelector('.road-select').setAttribute('aria-pressed', String(id === key));
        }
        preview(key);
    }

    function matchesFilter(item, filter) {
        return filter === 'all' || (filter === 'review' ? item.dataset.review === 'yes' : item.dataset.state === 'reached');
    }

    density.hidden = false;
    list.dataset.density = 'compact';
    density.addEventListener('click', event => {
        const button = event.target.closest('[data-density]');
        if (!button) return;
        list.dataset.density = button.dataset.density;
        for (const option of density.children) {
            option.setAttribute('aria-pressed', String(option === button));
        }
    });

    filters.hidden = false;
    filters.addEventListener('click', event => {
        const button = event.target.closest('[data-filter]');
        if (!button) return;
        for (const option of filters.children) {
            option.setAttribute('aria-pressed', String(option === button));
        }
        for (const item of items.values()) item.hidden = !matchesFilter(item, button.dataset.filter);
        for (const group of root.querySelectorAll('.road-group')) {
            group.hidden = !group.querySelector('.road-item:not([hidden])');
        }
        root.querySelector('.road-empty').hidden = !!root.querySelector('.road-group:not([hidden])');
        list.scrollTop = 0;
        preview(selected);
    });

    for (const [key, item] of items) {
        const expand = item.querySelector('.road-expand');
        const panel = document.getElementById(expand.getAttribute('aria-controls'));
        expand.hidden = false;
        expand.addEventListener('click', () => {
            panel.hidden = !panel.hidden;
            expand.setAttribute('aria-expanded', String(!panel.hidden));
        });
        item.querySelector('.road-select').addEventListener('click', () => select(selected === key ? '' : key));
        item.addEventListener('pointerenter', event => {
            if (event.pointerType !== 'touch') preview(key, false);
        });
        item.addEventListener('pointerleave', () => preview(selected));
        item.addEventListener('focusin', () => preview(key, false));
        item.addEventListener('focusout', event => {
            if (!item.contains(event.relatedTarget)) preview(selected);
        });
    }
    picker.hidden = false;
    picker.addEventListener('change', () => select(picker.value));

    window.performanceRadarReady?.then(gd => {
        if (gd.dataset.connected) return;
        gd.dataset.connected = 'true';
        const frame = gd.closest('.perf-radar-chart');
        const trace = gd.data[0];
        const labels = gd.layout.polar.angularaxis.ticktext.slice();
        const numbers = labels.map((_, i) => String(i + 1).padStart(2, '0'));
        const values = new Map(trace.theta.map((key, i) => [key, trace.r[i]]));
        const toggle = root.querySelector('.radar-scores');
        const positions = ['top center', 'top right', 'middle right', 'middle right', 'bottom right',
            'bottom center', 'bottom left', 'middle left', 'middle left', 'top left'];
        let lastWidth = 0;
        let pending = 0;

        function resize() {
            cancelAnimationFrame(pending);
            pending = requestAnimationFrame(() => {
                const width = frame.clientWidth;
                if (!width || width === lastWidth) return;
                lastWidth = width;
                const narrow = width < 440;
                const side = narrow ? 38 : 104;
                const vertical = narrow ? 36 : 52;
                const height = Math.max(180, Math.min(530, width - 2 * side + 2 * vertical));
                frame.firstElementChild.style.height = height + 'px';
                Plotly.relayout(gd, {
                    width, height, autosize: false,
                    hovermode: 'closest',
                    margin: { t: vertical, b: vertical, l: side, r: side },
                    'polar.angularaxis.ticktext': narrow ? numbers : labels,
                    'polar.angularaxis.tickfont.size': width < 510 ? 10 : 11
                });
            });
        }

        resize();
        if (typeof ResizeObserver !== 'undefined') {
            new ResizeObserver(resize).observe(frame);
        } else {
            window.addEventListener('resize', resize);
        }

        // Keep the closing point and coincident zero scores from duplicating labels.
        const firstZero = trace.r.indexOf(0);
        const scoreLabels = trace.r.map((score, i) => {
            if (i >= labels.length || score == null || (score === 0 && i !== firstZero)) return '';
            return String(score);
        });
        toggle.hidden = false;
        toggle.addEventListener('click', () => {
            const show = toggle.getAttribute('aria-pressed') !== 'true';
            toggle.setAttribute('aria-pressed', String(show));
            toggle.textContent = show ? toggle.dataset.hide : toggle.dataset.show;
            Plotly.restyle(gd, {
                mode: show ? 'lines+markers+text' : 'lines+markers',
                text: [scoreLabels], textposition: [positions], 'textfont.size': 11
            }, [0]);
        });

        // A separate, non-interactive spoke leaves the original marker colours intact.
        Plotly.addTraces(gd, {
            type: 'scatterpolar', mode: 'lines+markers', theta: [], r: [],
            hoverinfo: 'skip', showlegend: false, fill: 'none',
            line: { color: '#9768ed', width: 2, dash: 'dot' },
            marker: { color: '#9768ed', symbol: 'circle-open', line: { width: 2 } }
        }).then(() => {
            let animation;
            highlight = key => {
                cancelAnimationFrame(animation);
                animation = requestAnimationFrame(() => {
                    const score = values.get(key);
                    const radii = key ? [0, score, 100] : [];
                    Plotly.restyle(gd, {
                        theta: [radii.map(() => key)], r: [radii],
                        'marker.size': [[0, score == null ? 0 : 19, 0]],
                        connectgaps: true
                    }, [1]);
                });
            };
            if (active) highlight(active);
        });
        function pointKey(event) {
            const point = event.points.find(point => point.curveNumber === 0);
            return point && trace.theta[point.pointNumber];
        }
        gd.on('plotly_hover', event => {
            const key = pointKey(event);
            if (items.has(key)) preview(key);
        });
        gd.on('plotly_unhover', () => preview(selected));
        gd.on('plotly_click', event => {
            const key = pointKey(event);
            if (items.has(key)) select(selected === key ? '' : key);
        });
    });
})();
