/**
 * static/js/city_autosuggest.js
 * Global All-India + Organization City Autosuggestion widget.
 * Attaches automatically via event delegation to CRM city inputs
 * (including modals and comma-separated multi-city fields) using /api/cities/suggest.
 */
(function () {
    if (window.__CRM_CITY_AUTOSUGGEST_INIT) return;
    window.__CRM_CITY_AUTOSUGGEST_INIT = true;

    const STYLE_ID = 'crmGlobalCityAcStyles';
    const MENU_ID = 'crmGlobalCityAcMenu';
    const QUERY_CACHE = new Map();

    let activeInput = null;
    let activeResults = [];
    let activeIndex = -1;
    let debounceTimer = null;

    function injectStyles() {
        if (document.getElementById(STYLE_ID)) return;
        const st = document.createElement('style');
        st.id = STYLE_ID;
        st.textContent = `
            #${MENU_ID} {
                display: none;
                position: fixed;
                z-index: 99999;
                background: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 10px;
                box-shadow: 0 14px 32px rgba(15, 23, 42, 0.16);
                max-height: 240px;
                overflow-y: auto;
                box-sizing: border-box;
                font-family: inherit;
            }
            #${MENU_ID} .crm-city-ac-item {
                width: 100%;
                text-align: left;
                background: #ffffff;
                border: none;
                border-bottom: 1px solid #f1f5f9;
                padding: 0.54rem 0.82rem;
                cursor: pointer;
                font-family: inherit;
                font-size: 0.83rem;
                color: #0f172a;
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 8px;
                box-sizing: border-box;
            }
            #${MENU_ID} .crm-city-ac-item:last-child { border-bottom: none; }
            #${MENU_ID} .crm-city-ac-item:hover,
            #${MENU_ID} .crm-city-ac-item.is-active {
                background: #eef2ff;
            }
            #${MENU_ID} .crm-city-ac-badge {
                display: inline-block;
                font-size: 0.65rem;
                font-weight: 700;
                padding: 1px 6px;
                border-radius: 999px;
                background: #dcfce7;
                color: #166534;
                margin-left: 6px;
                vertical-align: middle;
            }
            #${MENU_ID} .crm-city-ac-state {
                font-size: 0.72rem;
                color: #64748b;
                white-space: nowrap;
            }
            #${MENU_ID} .crm-city-ac-empty {
                padding: 0.62rem 0.82rem;
                font-size: 0.78rem;
                color: #64748b;
            }
        `;
        document.head.appendChild(st);
    }

    function getMenu() {
        injectStyles();
        let menu = document.getElementById(MENU_ID);
        if (!menu) {
            menu = document.createElement('div');
            menu.id = MENU_ID;
            document.body.appendChild(menu);
        }
        return menu;
    }

    function esc(val) {
        return String(val ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    function isMultiMode(inp) {
        if (!inp) return false;
        return inp.dataset.cityMulti === '1' || inp.id === 'cities_input' || inp.name === 'cities';
    }

    function isTargetCityInput(el) {
        if (!el || el.tagName !== 'INPUT') return false;
        const t = (el.type || 'text').toLowerCase();
        if (t !== 'text' && t !== 'search') return false;
        if (el.readOnly || el.disabled) return false;
        if (el.dataset.citySuggest === 'off') return false;
        if (el.dataset.citySuggest === '1') return true;

        const id = (el.id || '').toLowerCase();
        const name = (el.name || '').toLowerCase();
        if (name === 'city' || name === 'cities' || name === 'cities_input') return true;
        if (id === 'city' || id === 'city_input' || id === 'cities_input') return true;
        if (id === 'nc_city' || id === 'nl_city' || id === 'nv_city' || id === 'inline-cust-city') return true;
        return false;
    }

    function getCurrentQueryToken(inp) {
        const val = inp.value || '';
        if (!isMultiMode(inp)) return val.trim();
        const parts = val.split(',');
        return (parts[parts.length - 1] || '').trim();
    }

    function getExistingMultiTokensLower(inp) {
        if (!isMultiMode(inp)) return new Set();
        const parts = (inp.value || '').split(',');
        parts.pop();
        return new Set(parts.map(p => p.trim().toLowerCase()).filter(Boolean));
    }

    function positionMenu(inp) {
        const menu = getMenu();
        const rect = inp.getBoundingClientRect();
        if (!rect.width && !rect.height) {
            closeMenu();
            return;
        }
        const spaceBelow = window.innerHeight - rect.bottom;
        const openAbove = spaceBelow < 180 && rect.top > spaceBelow;
        menu.style.left = `${Math.max(8, rect.left)}px`;
        menu.style.width = `${Math.max(220, rect.width)}px`;
        if (openAbove) {
            menu.style.top = 'auto';
            menu.style.bottom = `${Math.max(8, window.innerHeight - rect.top + 4)}px`;
        } else {
            menu.style.bottom = 'auto';
            menu.style.top = `${rect.bottom + 4}px`;
        }
    }

    function closeMenu() {
        const menu = document.getElementById(MENU_ID);
        if (menu) menu.style.display = 'none';
        activeIndex = -1;
    }

    function maybeFillState(inp, item) {
        if (!inp || !item || !item.state || item.state === 'Custom' || isMultiMode(inp)) return;
        const pairedIds = {
            nc_city: 'nc_state',
            nl_city: 'nl_state',
            nv_city: 'nv_state',
            'inline-cust-city': 'inline-cust-state',
        };
        let stateEl = null;
        if (inp.id && pairedIds[inp.id]) {
            stateEl = document.getElementById(pairedIds[inp.id]);
        } else if (inp.form) {
            stateEl = inp.form.querySelector('input[name="state"]');
        } else {
            stateEl = document.getElementById('state');
        }
        if (stateEl && !stateEl.value.trim()) {
            stateEl.value = item.state;
        }
    }

    function applySelection(item) {
        if (!activeInput || !item) return;
        const inp = activeInput;
        if (isMultiMode(inp)) {
            const parts = (inp.value || '').split(',');
            parts.pop();
            const prefix = parts.map(p => p.trim()).filter(Boolean);
            const seen = new Set(prefix.map(p => p.toLowerCase()));
            if (!seen.has(item.city.toLowerCase())) {
                prefix.push(item.city);
            }
            inp.value = prefix.join(', ') + ', ';
        } else {
            inp.value = item.city;
            maybeFillState(inp, item);
        }
        inp.dispatchEvent(new Event('change', { bubbles: true }));
        closeMenu();
    }

    function renderMenu(inp, items, token) {
        if (activeInput !== inp) return;
        const menu = getMenu();
        const existingMulti = getExistingMultiTokensLower(inp);
        const filtered = (items || []).filter(it => !existingMulti.has((it.city || '').toLowerCase()));
        activeResults = filtered;
        activeIndex = -1;

        if (!filtered.length) {
            menu.innerHTML = token
                ? `<div class="crm-city-ac-empty">No listed match — "<strong>${esc(token)}</strong>" will be saved cleanly in standard format.</div>`
                : `<div class="crm-city-ac-empty">Type to search any Indian city...</div>`;
        } else {
            menu.innerHTML = filtered.map((it, idx) => `
                <button type="button" class="crm-city-ac-item" data-idx="${idx}">
                    <span>
                        <strong>${esc(it.city)}</strong>
                        ${it.in_org ? '<span class="crm-city-ac-badge">In CRM</span>' : ''}
                    </span>
                    <span class="crm-city-ac-state">${esc(it.state || '')}</span>
                </button>
            `).join('');
            menu.querySelectorAll('.crm-city-ac-item').forEach(btn => {
                btn.addEventListener('mousedown', function (e) {
                    e.preventDefault();
                    const idx = Number(btn.getAttribute('data-idx'));
                    if (activeResults[idx]) applySelection(activeResults[idx]);
                });
            });
        }
        positionMenu(inp);
        menu.style.display = 'block';
    }

    function fetchSuggestions(inp) {
        const token = getCurrentQueryToken(inp);
        const cacheKey = token.toLowerCase();
        if (QUERY_CACHE.has(cacheKey)) {
            renderMenu(inp, QUERY_CACHE.get(cacheKey), token);
            return;
        }
        const params = new URLSearchParams({ limit: '30' });
        if (token) params.set('q', token);
        fetch(`/api/cities/suggest?${params.toString()}`, { headers: { 'Accept': 'application/json' } })
            .then(r => r.json())
            .then(res => {
                if (!res || !res.success || !Array.isArray(res.cities)) return;
                if (QUERY_CACHE.size > 150) QUERY_CACHE.clear();
                QUERY_CACHE.set(cacheKey, res.cities);
                renderMenu(inp, res.cities, token);
            })
            .catch(() => {});
    }

    function updateHighlight() {
        const menu = document.getElementById(MENU_ID);
        if (!menu) return;
        const rows = menu.querySelectorAll('.crm-city-ac-item');
        rows.forEach((r, idx) => r.classList.toggle('is-active', idx === activeIndex));
        if (activeIndex >= 0 && rows[activeIndex]) {
            rows[activeIndex].scrollIntoView({ block: 'nearest' });
        }
    }

    document.addEventListener('focusin', function (evt) {
        const el = evt.target;
        if (!isTargetCityInput(el)) return;
        el.setAttribute('autocomplete', 'off');
        activeInput = el;
        fetchSuggestions(el);
    });

    document.addEventListener('input', function (evt) {
        const el = evt.target;
        if (!isTargetCityInput(el)) return;
        activeInput = el;
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(() => fetchSuggestions(el), 120);
    });

    document.addEventListener('keydown', function (evt) {
        const el = evt.target;
        if (el !== activeInput) return;
        const menu = document.getElementById(MENU_ID);
        if (!menu || menu.style.display !== 'block') return;
        if (evt.key === 'ArrowDown') {
            if (!activeResults.length) return;
            evt.preventDefault();
            activeIndex = Math.min(activeIndex + 1, activeResults.length - 1);
            updateHighlight();
        } else if (evt.key === 'ArrowUp') {
            if (!activeResults.length) return;
            evt.preventDefault();
            activeIndex = Math.max(activeIndex - 1, 0);
            updateHighlight();
        } else if (evt.key === 'Enter' && activeIndex >= 0 && activeResults[activeIndex]) {
            evt.preventDefault();
            applySelection(activeResults[activeIndex]);
        } else if (evt.key === 'Escape') {
            closeMenu();
        }
    });

    document.addEventListener('focusout', function (evt) {
        if (evt.target !== activeInput) return;
        setTimeout(() => {
            if (document.activeElement !== activeInput) {
                closeMenu();
            }
        }, 120);
    });

    window.addEventListener('scroll', function () {
        if (activeInput && document.getElementById(MENU_ID)?.style.display === 'block') {
            positionMenu(activeInput);
        }
    }, true);

    window.addEventListener('resize', function () {
        if (activeInput && document.getElementById(MENU_ID)?.style.display === 'block') {
            positionMenu(activeInput);
        }
    });
})();
