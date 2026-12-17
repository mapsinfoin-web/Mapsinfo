/*
 * Shared product-listing filters (home "Shop All", collections, collection detail, search).
 *
 * The page provides its validated state in <script id="catalog-filter-config" type="application/json">
 * (built by store/catalog.py: client_state). Markup hooks:
 *   [data-filter-select][data-group]       <select> dropdown filters
 *   [data-group][data-value][data-label]   category tabs / pills (e.g. home category tabs)
 *   [data-filter-sort]      <select> with sort keys
 *   [data-filter-grid]      container of .col-card product cards
 *   [data-filter-empty]     "no results" message (client mode)
 *   [data-filter-chips]     active filter chips container
 *   [data-filter-badge]     active filter count badge
 *   [data-filter-reset]     reset all filters button
 *
 * mode "client": every product is in the page; cards are shown/hidden here.
 * mode "server": the server filters + paginates; a change reloads the page with the new query string.
 */
(function () {
    'use strict';

    var cfgEl = document.getElementById('catalog-filter-config');
    if (!cfgEl) return;
    var cfg;
    try { cfg = JSON.parse(cfgEl.textContent); } catch (e) { return; }

    var SINGLE = ['cat', 'sub', 'color', 'price', 'occasion', 'finish'];
    var ICONS = {
        cat: 'fa-layer-group', sub: 'fa-tags', color: 'fa-palette', price: 'fa-tag',
        occasion: 'fa-crown', finish: 'fa-wand-magic-sparkles', special: 'fa-star'
    };
    var state = cfg.state || {};
    SINGLE.forEach(function (k) { if (!state[k]) state[k] = 'all'; });
    if (!Array.isArray(state.special)) state.special = [];
    if (!state.sort) state.sort = 'featured';

    function all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
    function one(sel) { return document.querySelector(sel); }

    var grid = one('[data-filter-grid]');
    var cards = grid ? all('.col-card', grid) : [];
    cards.forEach(function (c, i) { c.setAttribute('data-order', String(i)); });

    function pillsFor(group) {
        return all('[data-group][data-value]').filter(function (p) { return p.getAttribute('data-group') === group; });
    }

    function pillFor(group, value) {
        return pillsFor(group).filter(function (p) { return p.getAttribute('data-value') === value; })[0] || null;
    }

    function selectFor(group) {
        return all('[data-filter-select]').filter(function (s) { return s.getAttribute('data-group') === group; })[0] || null;
    }

    function optionFor(group, value) {
        var sel = selectFor(group);
        if (!sel) return null;
        for (var i = 0; i < sel.options.length; i++) {
            if (sel.options[i].value === value) return sel.options[i];
        }
        return null;
    }

    function labelFor(group, value) {
        var opt = optionFor(group, value);
        if (opt) return opt.getAttribute('data-label') || opt.textContent.replace(/\s+/g, ' ').trim();
        var pill = pillFor(group, value);
        if (pill) return pill.getAttribute('data-label') || pill.textContent.replace(/\s+/g, ' ').trim();
        if (group === 'special' && cfg.specialLabels && cfg.specialLabels[value]) return cfg.specialLabels[value];
        if (group === 'price' && cfg.priceLabels && cfg.priceLabels[value]) return cfg.priceLabels[value];
        return value;
    }

    function isKnown(group, value) {
        return value === 'all' || !!optionFor(group, value) || !!pillFor(group, value);
    }

    function activeCount() {
        var n = 0;
        SINGLE.forEach(function (k) { if (state[k] !== 'all') n++; });
        return n + state.special.length;
    }

    /* ---------- painting ---------- */

    function paintControls() {
        all('[data-group][data-value]').forEach(function (p) {
            var g = p.getAttribute('data-group');
            var v = p.getAttribute('data-value');
            var on = (g === 'special') ? state.special.indexOf(v) !== -1 : (state[g] || 'all') === v;
            p.classList.toggle('active', on);
            p.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
        all('[data-filter-select]').forEach(function (sel) {
            var g = sel.getAttribute('data-group');
            var val = (g === 'special')
                ? (state.special && state.special.length ? state.special[0] : 'all')
                : (state[g] || 'all');
            if (!optionFor(g, val)) val = 'all';
            sel.value = val;
            var active = val !== 'all';
            sel.classList.toggle('is-active', active);
            var wrap = sel.closest('.filter-dd-wrap');
            if (wrap) wrap.classList.toggle('is-active', active);
        });
        var sortSel = one('[data-filter-sort]');
        if (sortSel) sortSel.value = state.sort;
    }

    function makeChip(group, value) {
        var chip = document.createElement('button');
        chip.type = 'button';
        chip.className = 'chip';
        chip.setAttribute('data-chip-group', group);
        chip.setAttribute('data-chip-value', value);
        var icon = document.createElement('i');
        icon.className = 'fas ' + (ICONS[group] || 'fa-tag');
        chip.appendChild(icon);
        chip.appendChild(document.createTextNode(' ' + labelFor(group, value) + ' '));
        var x = document.createElement('i');
        x.className = 'fas fa-times';
        chip.appendChild(x);
        chip.setAttribute('aria-label', 'Remove filter ' + labelFor(group, value));
        return chip;
    }

    function renderChips() {
        var box = one('[data-filter-chips]');
        var count = activeCount();
        if (box) {
            while (box.firstChild) box.removeChild(box.firstChild);
            SINGLE.forEach(function (k) {
                if (state[k] !== 'all') box.appendChild(makeChip(k, state[k]));
            });
            state.special.forEach(function (v) { box.appendChild(makeChip('special', v)); });
            if (count > 0) {
                var clear = document.createElement('button');
                clear.type = 'button';
                clear.className = 'chip chip-clear-all';
                clear.setAttribute('data-filter-reset', '');
                var ic = document.createElement('i');
                ic.className = 'fas fa-rotate-left';
                clear.appendChild(ic);
                clear.appendChild(document.createTextNode(' Clear All'));
                box.appendChild(clear);
            }
        }
        all('[data-filter-badge]').forEach(function (badge) {
            badge.textContent = String(count);
            badge.style.display = count > 0 ? 'inline-block' : 'none';
        });
    }

    /* ---------- URL ---------- */

    function queryString() {
        var params = new URLSearchParams();
        var extra = cfg.extraParams || {};
        Object.keys(extra).forEach(function (k) { if (extra[k]) params.set(k, extra[k]); });
        SINGLE.forEach(function (k) { if (state[k] !== 'all') params.set(k, state[k]); });
        if (state.special.length) params.set('special', state.special.join(','));
        if (state.sort && state.sort !== 'featured') params.set('sort', state.sort);
        var qs = params.toString();
        return qs ? '?' + qs : '';
    }

    function syncUrl() {
        try {
            window.history.replaceState(null, '', window.location.pathname + queryString() + window.location.hash);
        } catch (e) { /* ignore */ }
    }

    /* ---------- card decoration (image + link follow the chosen colour) ---------- */

    function parseJsonAttr(el, name) {
        try { return JSON.parse(el.getAttribute(name) || '{}') || {}; } catch (e) { return {}; }
    }

    function decorateCard(card) {
        var color = state.color;
        var imgEl = card.querySelector('.col-img-link img.primary-img') || card.querySelector('.col-img-link img');
        var defaultImg = card.getAttribute('data-default-img');
        var images = parseJsonAttr(card, 'data-color-images');
        var names = parseJsonAttr(card, 'data-color-names');
        if (imgEl) {
            if (color !== 'all' && images[color]) imgEl.src = images[color];
            else if (defaultImg) imgEl.src = defaultImg;
        }
        var links = all('.col-img-link, .col-title a, .col-btn-action.detail', card);
        links.forEach(function (a) {
            var base = a.getAttribute('data-base-href');
            if (!base) {
                base = (a.getAttribute('href') || '').split('?')[0];
                a.setAttribute('data-base-href', base);
            }
            if (!base) return;
            a.href = (color !== 'all' && names[color]) ? base + '?color=' + encodeURIComponent(names[color]) : base;
        });
    }

    function resetCardDecoration(card) {
        var imgEl = card.querySelector('.col-img-link img.primary-img') || card.querySelector('.col-img-link img');
        var defaultImg = card.getAttribute('data-default-img');
        if (imgEl && defaultImg) imgEl.src = defaultImg;
        all('.col-img-link, .col-title a, .col-btn-action.detail', card).forEach(function (a) {
            var base = a.getAttribute('data-base-href');
            if (base) a.href = base;
        });
    }

    function activeFilterLabels() {
        var labels = [];
        SINGLE.forEach(function (k) {
            if (state[k] !== 'all') labels.push(labelFor(k, state[k]));
        });
        state.special.forEach(function (v) { labels.push(labelFor('special', v)); });
        return labels;
    }

    /* ---------- client-side filtering ---------- */

    function words(card, attr) {
        return (card.getAttribute(attr) || '').split(/\s+/).filter(Boolean);
    }

    function cardMatches(card) {
        if (state.sub !== 'all' && words(card, 'data-styles').indexOf(state.sub) === -1) return false;
        if (state.color !== 'all' && words(card, 'data-colors').indexOf(state.color) === -1) return false;
        if (state.price !== 'all' && words(card, 'data-price-buckets').indexOf(state.price) === -1) return false;
        if (state.occasion !== 'all' && words(card, 'data-occasions').indexOf(state.occasion) === -1) return false;
        if (state.finish !== 'all' && words(card, 'data-finishes').indexOf(state.finish) === -1) return false;
        if (state.cat === 'sale' && card.getAttribute('data-is-sale') !== 'true') return false;
        if (state.cat !== 'all' && state.cat !== 'sale') {
            var c = (card.getAttribute('data-category') || '').toLowerCase();
            var p = (card.getAttribute('data-parent-category') || '').toLowerCase();
            if (c !== state.cat && p !== state.cat) return false;
        }
        for (var i = 0; i < state.special.length; i++) {
            var sp = state.special[i];
            if (sp === 'instock' && card.getAttribute('data-in-stock') !== 'true') return false;
            if (sp === 'sale' && card.getAttribute('data-is-sale') !== 'true') return false;
            if (sp === 'new' && card.getAttribute('data-is-new') !== 'true') return false;
        }
        return true;
    }

    function sortCardList(list) {
        var num = function (c, a) { return parseFloat(c.getAttribute(a) || '0') || 0; };
        return list.slice().sort(function (a, b) {
            var stockDiff = (b.getAttribute('data-in-stock') === 'true' ? 1 : 0) - (a.getAttribute('data-in-stock') === 'true' ? 1 : 0);
            if (stockDiff !== 0) return stockDiff;
            if (state.sort === 'price-asc') return num(a, 'data-price') - num(b, 'data-price') || num(a, 'data-order') - num(b, 'data-order');
            if (state.sort === 'price-desc') return num(b, 'data-price') - num(a, 'data-price') || num(a, 'data-order') - num(b, 'data-order');
            if (state.sort === 'newest') return num(b, 'data-created') - num(a, 'data-created') || num(a, 'data-order') - num(b, 'data-order');
            return num(a, 'data-order') - num(b, 'data-order'); // featured = original order
        });
    }

    function updateResultsBanner(visible, hasFilters) {
        var banner = one('[data-results-banner]');
        if (!banner) return;
        if (!hasFilters) {
            banner.hidden = true;
            return;
        }
        var countEl = banner.querySelector('[data-results-count]');
        var labelEl = banner.querySelector('[data-results-label]');
        if (countEl) countEl.textContent = visible + (visible === 1 ? ' product' : ' products');
        if (labelEl) labelEl.textContent = activeFilterLabels().join(' • ');
        banner.hidden = false;
    }

    function applyClient() {
        var hasFilters = activeCount() > 0;
        var otherSection = one('[data-other-products-section]');
        var otherGrid = otherSection ? otherSection.querySelector('[data-other-products-grid]') : null;
        var staticOther = otherSection && otherSection.getAttribute('data-static-other') === 'true';

        var matched = [];
        var unmatched = [];
        cards.forEach(function (card) {
            if (cardMatches(card)) {
                matched.push(card);
            } else {
                unmatched.push(card);
            }
        });

        if (otherSection && otherGrid && !staticOther) {
            var sortedMatched = sortCardList(matched);
            sortedMatched.forEach(function (card) {
                card.classList.remove('hide');
                decorateCard(card);
                grid.appendChild(card);
            });

            if (hasFilters && unmatched.length > 0) {
                var preferredParent = '';
                if (matched.length > 0) {
                    preferredParent = (matched[0].getAttribute('data-parent-category') || '').toLowerCase();
                }
                var num = function (c, a) { return parseFloat(c.getAttribute(a) || '0') || 0; };
                var sortedOther = unmatched.slice().sort(function (a, b) {
                    var stockDiff = (b.getAttribute('data-in-stock') === 'true' ? 1 : 0) - (a.getAttribute('data-in-stock') === 'true' ? 1 : 0);
                    if (stockDiff !== 0) return stockDiff;
                    if (preferredParent) {
                        var aPref = ((a.getAttribute('data-parent-category') || '').toLowerCase() === preferredParent) ? 1 : 0;
                        var bPref = ((b.getAttribute('data-parent-category') || '').toLowerCase() === preferredParent) ? 1 : 0;
                        if (aPref !== bPref) return bPref - aPref;
                    }
                    return num(a, 'data-order') - num(b, 'data-order');
                });
                var maxOther = 12;
                sortedOther.forEach(function (card, idx) {
                    card.classList.toggle('hide', idx >= maxOther);
                    resetCardDecoration(card);
                    otherGrid.appendChild(card);
                });
                var descEl = otherSection.querySelector('[data-other-products-desc]');
                if (descEl) {
                    var colName = otherSection.getAttribute('data-collection-name') || '';
                    var labelText = activeFilterLabels().join(', ');
                    if (colName) {
                        descEl.textContent = 'Showing only "' + labelText + '" above. Explore other products from our ' + colName + ' collection below.';
                    } else {
                        descEl.textContent = 'Showing only "' + labelText + '" above. Explore other products from our collections below.';
                    }
                }
                otherSection.hidden = false;
            } else {
                unmatched.forEach(function (card) {
                    card.classList.add('hide');
                    grid.appendChild(card);
                });
                otherSection.hidden = true;
            }
        } else {
            cards.forEach(function (card) {
                var ok = cardMatches(card);
                card.classList.toggle('hide', !ok);
                if (ok) decorateCard(card);
            });
            sortCardList(cards).forEach(function (c) { grid.appendChild(c); });
        }

        var visible = matched.length;
        updateResultsBanner(visible, hasFilters);
        var empty = one('[data-filter-empty]');
        if (empty) empty.style.display = (cards.length > 0 && visible === 0) ? 'block' : 'none';
        all('[data-filter-visible-count]').forEach(function (el) { el.textContent = String(visible); });
    }

    /* ---------- state changes ---------- */

    function commit() {
        paintControls();
        renderChips();
        if (cfg.mode === 'server') {
            window.location.href = window.location.pathname + queryString() + (cfg.anchor ? '#' + cfg.anchor : '');
            return;
        }
        applyClient();
        syncUrl();
    }

    function setFilter(group, value) {
        if (group === 'special') {
            if (!value || value === 'all') {
                state.special = [];
            } else {
                var i = state.special.indexOf(value);
                if (i === -1) state.special.push(value); else state.special.splice(i, 1);
            }
        } else if (SINGLE.indexOf(group) !== -1) {
            if (!isKnown(group, value)) return;
            state[group] = value;
        } else {
            return;
        }
        commit();
    }

    function removeFilter(group, value) {
        if (group === 'special') {
            state.special = state.special.filter(function (v) { return v !== value; });
        } else {
            state[group] = 'all';
        }
        commit();
    }

    function resetFilters() {
        SINGLE.forEach(function (k) { state[k] = 'all'; });
        state.special = [];
        commit();
    }

    document.addEventListener('click', function (e) {
        var t = e.target;
        if (!t || !t.closest) return;
        var toggle = t.closest('[data-filter-panel-toggle]');
        if (toggle) {
            e.preventDefault();
            var panel = one('[data-filter-panel]');
            if (!panel) return;
            var isOpen = panel.classList.toggle('is-open');
            toggle.classList.toggle('open', isOpen);
            toggle.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
            return;
        }
        var chip = t.closest('[data-chip-group]');
        if (chip) {
            e.preventDefault();
            removeFilter(chip.getAttribute('data-chip-group'), chip.getAttribute('data-chip-value'));
            return;
        }
        if (t.closest('[data-filter-reset]')) { e.preventDefault(); resetFilters(); return; }
        var pill = t.closest('[data-group][data-value]');
        if (pill) {
            e.preventDefault();
            setFilter(pill.getAttribute('data-group'), pill.getAttribute('data-value'));
        }
    });

    document.addEventListener('change', function (e) {
        var t = e.target;
        if (!t || !t.matches) return;
        if (t.matches('[data-filter-select]')) {
            var group = t.getAttribute('data-group');
            var val = t.value || 'all';
            if (group === 'special') {
                state.special = (val === 'all') ? [] : [val];
                commit();
            } else {
                setFilter(group, val);
            }
            return;
        }
        if (t.matches('[data-filter-sort]')) {
            state.sort = t.value || 'featured';
            commit();
        }
    });

    // Public hooks kept for other scripts (e.g. product_detail "shop this colour" links)
    window.catalogFilters = { set: setFilter, reset: resetFilters, state: state };
    window.applyColorFilter = function (slug) { setFilter('color', slug || 'all'); };

    /* ---------- init ---------- */
    function init() {
        grid = one('[data-filter-grid]');
        cards = grid ? all('.col-card', grid) : [];
        cards.forEach(function (c, i) { c.setAttribute('data-order', String(i)); });
        paintControls();
        renderChips();
        if (cfg.mode === 'server') {
            cards.forEach(decorateCard);
        } else {
            applyClient();
            syncUrl();
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

    window.addEventListener('pageshow', function (e) {
        if (e.persisted) {
            paintControls();
            renderChips();
        }
    });
})();
