/* Sur en Precios — Interactive Offline Evolution Report Engine
 * Zero-dependency SVG charting with adaptive calendar ticks, drag-to-zoom,
 * mouse-wheel zoom, pan, overview brush minimap, multi-city overlay, Base-100
 * indexing, interactive tab charts, and sortable tables.
 */
(function (root) {
    'use strict';

    const SVG_NS = 'http://www.w3.org/2000/svg';
    const DAY_MS = 86400000;
    const MONTHS_ES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
    const DAYS_ES = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
    const CITY_PALETTE = [
        '#38bdf8', '#f59e0b', '#22c55e', '#f43f5e', '#a78bfa',
        '#2dd4bf', '#fb923c', '#e879f9', '#84cc16', '#60a5fa', '#fbbf24'
    ];

    // -------------------------------------------------------------------------
    // Pure Math, Date & Axis Helpers (exported for Node unit verification)
    // -------------------------------------------------------------------------

    function parseIsoUTC(iso) {
        if (!iso || typeof iso !== 'string') return NaN;
        const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso.trim());
        if (!m) return NaN;
        return Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    }

    function formatIsoUTC(ts) {
        if (!Number.isFinite(ts)) return '';
        const d = new Date(ts);
        const y = d.getUTCFullYear();
        const m = String(d.getUTCMonth() + 1).padStart(2, '0');
        const day = String(d.getUTCDate()).padStart(2, '0');
        return `${y}-${m}-${day}`;
    }

    function formatShortDateEs(ts, includeYear) {
        const d = new Date(ts);
        const day = d.getUTCDate();
        const mon = MONTHS_ES[d.getUTCMonth()];
        if (includeYear) {
            return `${day} ${mon} ${String(d.getUTCFullYear()).slice(-2)}`;
        }
        return `${day} ${mon}`;
    }

    function formatFullDateEs(iso) {
        const ts = parseIsoUTC(iso);
        if (!Number.isFinite(ts)) return iso || '';
        const d = new Date(ts);
        return `${DAYS_ES[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS_ES[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
    }

    function escapeHtml(str) {
        if (str === null || str === undefined) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function formatARS(val) {
        if (val === null || val === undefined || !Number.isFinite(val)) return 'N/D';
        return '$ ' + Math.round(val).toLocaleString('es-AR');
    }

    function formatCompactARS(val) {
        if (val === null || val === undefined || !Number.isFinite(val)) return 'N/D';
        const abs = Math.abs(val);
        if (abs >= 1000000) {
            return '$ ' + (val / 1000000).toFixed(2).replace('.', ',') + 'M';
        }
        if (abs >= 10000) {
            return '$ ' + Math.round(val).toLocaleString('es-AR');
        }
        return '$ ' + Math.round(val).toLocaleString('es-AR');
    }

    function formatPct(val, showSign) {
        if (showSign === undefined) showSign = true;
        if (val === null || val === undefined || !Number.isFinite(val)) return '-';
        const sign = (showSign && val > 0) ? '+' : '';
        return sign + val.toFixed(2) + '%';
    }

    /**
     * Computes clean, non-overlapping calendar ticks along [minTs, maxTs].
     * Guarantees minimum pixel separation between rendered tick labels.
     */
    function computeTimeTicks(minTs, maxTs, plotWidth, minSpacingPx) {
        const minGap = minSpacingPx || 86;
        if (!Number.isFinite(minTs) || !Number.isFinite(maxTs)) return [];
        const width = Math.max(120, plotWidth || 600);
        const multiYear = new Date(minTs).getUTCFullYear() !== new Date(maxTs).getUTCFullYear();

        if (maxTs <= minTs) {
            return [{ ts: minTs, label: formatShortDateEs(minTs, multiYear) }];
        }

        const spanDays = (maxTs - minTs) / DAY_MS;
        const maxTicks = Math.max(2, Math.floor(width / minGap));

        // Candidate calendar intervals
        const daySteps = [1, 2, 3, 5, 7, 10, 14, 21];
        let ticks = [];

        let chosenDays = null;
        for (let i = 0; i < daySteps.length; i++) {
            const step = daySteps[i];
            if (spanDays / step <= maxTicks) {
                chosenDays = step;
                break;
            }
        }

        if (chosenDays !== null) {
            let cur;
            if (chosenDays === 7 || chosenDays === 14) {
                // Align to Mondays for crisp weekly rhythm
                const startDate = new Date(minTs);
                const dow = startDate.getUTCDay(); // 0=Sun, 1=Mon
                const deltaToMon = (8 - dow) % 7;
                cur = minTs + deltaToMon * DAY_MS;
                if (cur > maxTs) cur = minTs;
            } else {
                cur = minTs;
            }
            while (cur <= maxTs + 1) {
                ticks.push({ ts: cur, label: formatShortDateEs(cur, multiYear) });
                cur += chosenDays * DAY_MS;
            }
            // Ensure start is represented if far from first Monday
            if (ticks.length && ticks[0].ts > minTs) {
                const pxDist = ((ticks[0].ts - minTs) / (maxTs - minTs)) * width;
                if (pxDist >= minGap * 0.9) {
                    ticks.unshift({ ts: minTs, label: formatShortDateEs(minTs, multiYear) });
                }
            }
        } else {
            // Month-based stepping (1, 2, 3, 6, 12 months)
            const monthSteps = [1, 2, 3, 6, 12];
            let mStep = 12;
            const spanMonths = spanDays / 30.4375;
            for (let i = 0; i < monthSteps.length; i++) {
                if (spanMonths / monthSteps[i] <= maxTicks) {
                    mStep = monthSteps[i];
                    break;
                }
            }
            const d0 = new Date(minTs);
            let y = d0.getUTCFullYear();
            let m = d0.getUTCMonth();
            if (d0.getUTCDate() > 1) {
                m += 1;
                if (m >= 12) { m = 0; y += 1; }
            }
            while (true) {
                const ts = Date.UTC(y, m, 1);
                if (ts > maxTs) break;
                const lbl = multiYear
                    ? `${MONTHS_ES[m]} ${String(y).slice(-2)}`
                    : `1 ${MONTHS_ES[m]}`;
                ticks.push({ ts: ts, label: lbl });
                m += mStep;
                while (m >= 12) { m -= 12; y += 1; }
            }
            if (!ticks.length) {
                ticks.push({ ts: minTs, label: formatShortDateEs(minTs, multiYear) });
                ticks.push({ ts: maxTs, label: formatShortDateEs(maxTs, multiYear) });
            }
        }

        // Strict pixel-clearance filter so labels can NEVER overlap
        const minClearance = Math.min(minGap * 0.82, 74);
        const filtered = [];
        let lastX = -Infinity;
        for (let i = 0; i < ticks.length; i++) {
            const x = ((ticks[i].ts - minTs) / (maxTs - minTs)) * width;
            if (x - lastX >= minClearance) {
                filtered.push(ticks[i]);
                lastX = x;
            }
        }
        return filtered.length ? filtered : [{ ts: minTs, label: formatShortDateEs(minTs, multiYear) }];
    }

    /**
     * Generates clean human-friendly Y-axis ticks using 1/2/2.5/5 * 10^n steps.
     */
    function computeNiceNumericTicks(minVal, maxVal, targetCount) {
        const n = targetCount || 5;
        if (!Number.isFinite(minVal) || !Number.isFinite(maxVal)) {
            return { min: 0, max: 100, ticks: [0, 25, 50, 75, 100] };
        }
        if (maxVal === minVal) {
            const pad = Math.abs(minVal) * 0.05 || 10;
            minVal -= pad;
            maxVal += pad;
        }
        const rawRange = maxVal - minVal;
        const roughStep = rawRange / Math.max(2, n);
        const mag = Math.pow(10, Math.floor(Math.log10(roughStep)));
        const residual = roughStep / mag;
        let niceMult = 1;
        if (residual <= 1.2) niceMult = 1;
        else if (residual <= 2.2) niceMult = 2;
        else if (residual <= 3.0) niceMult = 2.5;
        else if (residual <= 5.5) niceMult = 5;
        else niceMult = 10;

        const step = niceMult * mag;
        const niceMin = Math.floor(minVal / step) * step;
        const niceMax = Math.ceil(maxVal / step) * step;
        const ticks = [];
        for (let v = niceMin; v <= niceMax + step * 0.001; v += step) {
            ticks.push(Number(v.toPrecision(10)));
        }
        return { min: niceMin, max: niceMax, ticks: ticks };
    }

    function clampWindow(startTs, endTs, fullMinTs, fullMaxTs, minSpanMs) {
        const minSpan = Math.min(minSpanMs || DAY_MS, Math.max(0, fullMaxTs - fullMinTs));
        if (fullMaxTs <= fullMinTs) {
            return [fullMinTs, fullMaxTs];
        }
        let s = Number.isFinite(startTs) ? startTs : fullMinTs;
        let e = Number.isFinite(endTs) ? endTs : fullMaxTs;
        if (s > e) {
            const tmp = s; s = e; e = tmp;
        }
        if (e - s < minSpan) {
            const mid = (s + e) / 2;
            s = mid - minSpan / 2;
            e = mid + minSpan / 2;
        }
        if (s < fullMinTs) {
            e = Math.min(fullMaxTs, e + (fullMinTs - s));
            s = fullMinTs;
        }
        if (e > fullMaxTs) {
            s = Math.max(fullMinTs, s - (e - fullMaxTs));
            e = fullMaxTs;
        }
        return [Math.round(s), Math.round(e)];
    }

    // Export pure helpers if loaded in Node (unit testing)
    const exportedHelpers = {
        parseIsoUTC,
        formatIsoUTC,
        formatShortDateEs,
        formatFullDateEs,
        computeTimeTicks,
        computeNiceNumericTicks,
        clampWindow,
        escapeHtml,
        formatARS,
        formatPct
    };

    if (typeof module !== 'undefined' && module.exports) {
        module.exports = exportedHelpers;
    }
    if (typeof document === 'undefined') {
        return;
    }

    // -------------------------------------------------------------------------
    // Browser Application State & SVG Utility
    // -------------------------------------------------------------------------

    const RAW_DATA = JSON.parse(document.getElementById('evolution-data').textContent);

    function svgEl(tag, attrs, textContent) {
        const el = document.createElementNS(SVG_NS, tag);
        if (attrs) {
            Object.keys(attrs).forEach(k => {
                if (attrs[k] !== undefined && attrs[k] !== null) {
                    el.setAttribute(k, String(attrs[k]));
                }
            });
        }
        if (textContent !== undefined && textContent !== null) {
            el.textContent = String(textContent);
        }
        return el;
    }

    const STATE = {
        basketKey: '',
        city: '',
        fullMinTs: NaN,
        fullMaxTs: NaN,
        viewStartTs: NaN,
        viewEndTs: NaN,
        activePreset: 'all',
        chartView: 'detail',     // 'detail' | 'compare'
        scaleMode: 'ars',        // 'ars' | 'base100'
        dragMode: 'zoom',        // 'zoom' | 'pan'
        seriesVisible: {
            ref: true,
            min: true,
            max: true,
            best_store_total: true
        },
        compareCities: new Set(),
        citySort: 'ref_asc',
        driverMetric: 'contribution', // 'contribution' | 'change_pct'
        driverLimit: 12,
        driverSearch: '',
        driverSort: { key: 'contribution_pct', dir: -1 },
        storeScope: 'city',           // 'city' | 'all'
        storeSort: { key: 'share_pct', dir: -1 },
        historySort: { key: 'date', dir: -1 },
        highlightedDate: null
    };

    // -------------------------------------------------------------------------
    // Data Accessors
    // -------------------------------------------------------------------------

    function getCitySeriesRaw(basketKey, city) {
        const raw = (RAW_DATA.trends[basketKey] || {})[city] || [];
        return raw.map(r => ({
            ...r,
            ts: parseIsoUTC(r.date)
        })).filter(r => Number.isFinite(r.ts)).sort((a, b) => a.ts - b.ts);
    }

    function getBasketDateBounds(basketKey, city) {
        const citySeries = getCitySeriesRaw(basketKey, city);
        if (citySeries.length) {
            return [citySeries[0].ts, citySeries[citySeries.length - 1].ts];
        }
        const allCityMap = RAW_DATA.trends[basketKey] || {};
        let minTs = Infinity;
        let maxTs = -Infinity;
        Object.keys(allCityMap).forEach(c => {
            (allCityMap[c] || []).forEach(r => {
                const t = parseIsoUTC(r.date);
                if (Number.isFinite(t)) {
                    if (t < minTs) minTs = t;
                    if (t > maxTs) maxTs = t;
                }
            });
        });
        if (Number.isFinite(minTs) && Number.isFinite(maxTs)) return [minTs, maxTs];
        const fallback0 = RAW_DATA.date_range && RAW_DATA.date_range[0] ? parseIsoUTC(RAW_DATA.date_range[0]) : NaN;
        const fallback1 = RAW_DATA.date_range && RAW_DATA.date_range[1] ? parseIsoUTC(RAW_DATA.date_range[1]) : NaN;
        return [fallback0, fallback1];
    }

    function getVisibleSeries(basketKey, city) {
        const all = getCitySeriesRaw(basketKey, city);
        if (!all.length) return [];
        const s = STATE.viewStartTs;
        const e = STATE.viewEndTs;
        return all.filter(r => (!Number.isFinite(s) || r.ts >= s) && (!Number.isFinite(e) || r.ts <= e));
    }

    function getDefaultCompareCities(basketKey, primaryCity) {
        const cityMap = RAW_DATA.trends[basketKey] || {};
        const comp = RAW_DATA.city_comparisons[basketKey];
        const ranked = [];
        if (comp && comp.rows) {
            comp.rows.forEach(r => {
                if (cityMap[r.city] && cityMap[r.city].length) {
                    ranked.push(r.city);
                }
            });
        }
        Object.keys(cityMap).forEach(c => {
            if (!ranked.includes(c) && cityMap[c].length) ranked.push(c);
        });
        const picked = new Set();
        if (primaryCity && cityMap[primaryCity] && cityMap[primaryCity].length) {
            picked.add(primaryCity);
        }
        for (let i = 0; i < ranked.length && picked.size < 4; i++) {
            picked.add(ranked[i]);
        }
        return picked;
    }

    // -------------------------------------------------------------------------
    // Window / Filter Synchronization
    // -------------------------------------------------------------------------

    function syncDateInputsFromState() {
        const dtSince = document.getElementById('dt-since');
        const dtUntil = document.getElementById('dt-until');
        if (Number.isFinite(STATE.viewStartTs)) dtSince.value = formatIsoUTC(STATE.viewStartTs);
        if (Number.isFinite(STATE.viewEndTs)) dtUntil.value = formatIsoUTC(STATE.viewEndTs);

        // Update preset buttons
        document.querySelectorAll('[data-preset]').forEach(btn => {
            btn.classList.toggle('active', btn.getAttribute('data-preset') === STATE.activePreset);
        });

        // Update zoom badge
        const badge = document.getElementById('zoom-window-badge');
        if (badge && Number.isFinite(STATE.viewStartTs) && Number.isFinite(STATE.viewEndTs)) {
            const days = Math.max(1, Math.round((STATE.viewEndTs - STATE.viewStartTs) / DAY_MS) + 1);
            const isZoomed = (STATE.viewStartTs > STATE.fullMinTs + DAY_MS * 0.5) ||
                             (STATE.viewEndTs < STATE.fullMaxTs - DAY_MS * 0.5);
            const multiY = new Date(STATE.viewStartTs).getUTCFullYear() !== new Date(STATE.viewEndTs).getUTCFullYear();
            badge.textContent = `${formatShortDateEs(STATE.viewStartTs, multiY)} – ${formatShortDateEs(STATE.viewEndTs, multiY)} (${days}d)`;
            badge.style.display = 'inline-flex';
            const resetBtn = document.getElementById('btn-zoom-reset');
            if (resetBtn) resetBtn.disabled = !isZoomed;
        }
    }

    function setViewWindow(startTs, endTs, presetName) {
        const clamped = clampWindow(startTs, endTs, STATE.fullMinTs, STATE.fullMaxTs, DAY_MS);
        STATE.viewStartTs = clamped[0];
        STATE.viewEndTs = clamped[1];
        STATE.activePreset = presetName || 'custom';
        syncDateInputsFromState();
        updateKPICards();
        renderTimeSeriesChart();
        renderOverviewBrush();
        renderHistoryTable();
    }

    function applyRangePreset(preset) {
        if (!Number.isFinite(STATE.fullMaxTs)) return;
        if (preset === 'all') {
            setViewWindow(STATE.fullMinTs, STATE.fullMaxTs, 'all');
            return;
        }
        const days = parseInt(preset, 10);
        if (!Number.isFinite(days) || days <= 0) return;
        const start = Math.max(STATE.fullMinTs, STATE.fullMaxTs - (days - 1) * DAY_MS);
        setViewWindow(start, STATE.fullMaxTs, String(days));
    }

    function zoomByFactor(factor, anchorTs) {
        if (!Number.isFinite(STATE.viewStartTs) || !Number.isFinite(STATE.viewEndTs)) return;
        const span = STATE.viewEndTs - STATE.viewStartTs;
        if (span <= 0) return;
        const fullSpan = STATE.fullMaxTs - STATE.fullMinTs;
        const newSpan = Math.max(DAY_MS, Math.min(fullSpan, span * factor));
        const anchor = Number.isFinite(anchorTs) ? anchorTs : (STATE.viewStartTs + span / 2);
        const ratio = (anchor - STATE.viewStartTs) / span;
        const nextStart = anchor - ratio * newSpan;
        const nextEnd = nextStart + newSpan;
        const isFull = newSpan >= fullSpan - DAY_MS * 0.5;
        setViewWindow(nextStart, nextEnd, isFull ? 'all' : 'custom');
    }

    // -------------------------------------------------------------------------
    // KPI Cards
    // -------------------------------------------------------------------------

    function updateKPICards() {
        const series = getVisibleSeries(STATE.basketKey, STATE.city);
        const kpiRef = document.getElementById('kpi-ref-price');
        const kpiRefSub = document.getElementById('kpi-ref-subtext');
        const kpiVar = document.getElementById('kpi-variation');
        const kpiVarSub = document.getElementById('kpi-var-subtext');
        const kpiVarCard = document.getElementById('kpi-card-variation');
        const kpiBest = document.getElementById('kpi-best-store-price');
        const kpiBestLbl = document.getElementById('kpi-best-store-label');
        const kpiGap = document.getElementById('kpi-regional-gap');
        const kpiGapSub = document.getElementById('kpi-regional-subtext');

        if (!series.length) {
            kpiRef.textContent = 'N/D';
            kpiRefSub.textContent = 'Sin datos en ventana';
            kpiVar.textContent = '-';
            kpiVarSub.textContent = 'Sin serie para el período';
            kpiVarCard.className = 'kpi-card';
            kpiBest.textContent = 'N/D';
            kpiBestLbl.textContent = 'Sin datos';
            kpiGap.textContent = '-';
            return;
        }

        const latest = series[series.length - 1];
        const first = series[0];

        kpiRef.textContent = formatARS(latest.ref);
        kpiRefSub.textContent = `Al ${latest.date} (${latest.matched_items}/${latest.requested_items} ítems)`;

        // Use complete days when available for accurate apples-to-apples variation
        const complete = series.filter(r => r.matched_items === r.requested_items && r.ref > 0);
        const vFirst = complete.length >= 2 ? complete[0] : first;
        const vLast = complete.length >= 2 ? complete[complete.length - 1] : latest;

        let varPct = null;
        if (vFirst.ref && vLast.ref && vFirst.ref > 0) {
            varPct = ((vLast.ref - vFirst.ref) / vFirst.ref) * 100;
        }
        kpiVar.textContent = formatPct(varPct);
        kpiVarSub.textContent = `${vFirst.date} → ${vLast.date} (${series.length} obs.)`;
        kpiVarCard.className = 'kpi-card ' + (varPct > 0 ? 'danger' : (varPct < 0 ? 'success' : ''));

        kpiBest.textContent = formatARS(latest.best_store_total);
        kpiBestLbl.textContent = latest.best_store_label || 'Sin súper con 100% de canasta';

        const comparisons = RAW_DATA.city_comparisons[STATE.basketKey];
        if (comparisons && comparisons.rows) {
            const cityRow = comparisons.rows.find(r => r.city.toLowerCase() === STATE.city.toLowerCase());
            if (cityRow && cityRow.gap_vs_regional_pct !== null && cityRow.gap_vs_regional_pct !== undefined) {
                kpiGap.textContent = formatPct(cityRow.gap_vs_regional_pct);
                kpiGapSub.textContent = `Ref. Provincial: ${formatARS(comparisons.regional_reference)}`;
            } else {
                kpiGap.textContent = 'N/D';
                kpiGapSub.textContent = 'Canasta incompleta en la última fecha';
            }
        }
    }

    // -------------------------------------------------------------------------
    // Series Legend / Multi-City Selector Bar
    // -------------------------------------------------------------------------

    function renderSeriesControls() {
        const wrap = document.getElementById('series-toggles-wrap');
        wrap.innerHTML = '';

        if (STATE.chartView === 'detail') {
            const defs = [
                { key: 'ref', label: 'Referencia', color: '#38bdf8' },
                { key: 'min', label: 'Mínimo Óptimo', color: '#22c55e' },
                { key: 'max', label: 'Máximo', color: '#ef4444' },
                { key: 'best_store_total', label: 'Mejor Comercio', color: '#f59e0b' }
            ];
            defs.forEach(def => {
                const lbl = document.createElement('label');
                lbl.className = 'toggle-item' + (STATE.seriesVisible[def.key] ? '' : ' off');
                const chk = document.createElement('input');
                chk.type = 'checkbox';
                chk.checked = !!STATE.seriesVisible[def.key];
                chk.addEventListener('change', () => {
                    STATE.seriesVisible[def.key] = chk.checked;
                    lbl.classList.toggle('off', !chk.checked);
                    renderTimeSeriesChart();
                });
                const dot = document.createElement('span');
                dot.className = 'toggle-color';
                dot.style.background = def.color;
                lbl.appendChild(chk);
                lbl.appendChild(dot);
                lbl.appendChild(document.createTextNode(def.label));
                wrap.appendChild(lbl);
            });
        } else {
            const cityMap = RAW_DATA.trends[STATE.basketKey] || {};
            const availCities = RAW_DATA.cities.filter(c => cityMap[c] && cityMap[c].length);
            availCities.forEach((cityName, idx) => {
                const color = CITY_PALETTE[idx % CITY_PALETTE.length];
                const isOn = STATE.compareCities.has(cityName);
                const lbl = document.createElement('label');
                lbl.className = 'toggle-item' + (isOn ? '' : ' off');
                const chk = document.createElement('input');
                chk.type = 'checkbox';
                chk.checked = isOn;
                chk.addEventListener('change', () => {
                    if (chk.checked) STATE.compareCities.add(cityName);
                    else STATE.compareCities.delete(cityName);
                    lbl.classList.toggle('off', !chk.checked);
                    renderTimeSeriesChart();
                });
                const dot = document.createElement('span');
                dot.className = 'toggle-color';
                dot.style.background = color;
                lbl.appendChild(chk);
                lbl.appendChild(dot);
                lbl.appendChild(document.createTextNode(cityName));
                wrap.appendChild(lbl);
            });
        }
    }

    // -------------------------------------------------------------------------
    // Main Interactive Time-Series SVG Chart
    // -------------------------------------------------------------------------

    function renderTimeSeriesChart() {
        const svg = document.getElementById('svg-time-series');
        const container = document.getElementById('time-series-container');
        const tooltip = document.getElementById('chart-tooltip');
        svg.innerHTML = '';
        tooltip.style.display = 'none';

        const width = Math.max(320, Math.floor(container.clientWidth || 960));
        const height = Math.max(280, Math.floor(container.clientHeight || 390));
        svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
        svg.setAttribute('width', String(width));
        svg.setAttribute('height', String(height));

        const padLeft = width < 520 ? 64 : 84;
        const padRight = 24;
        const padTop = 18;
        const padBottom = 42;
        const plotW = Math.max(80, width - padLeft - padRight);
        const plotH = Math.max(80, height - padTop - padBottom);

        // Build active series descriptors: [{ id, label, color, cssClass, points: [{ts, date, val, raw, baseVal}] }]
        const activeSeries = [];
        const base100 = STATE.scaleMode === 'base100';

        if (STATE.chartView === 'detail') {
            const visible = getVisibleSeries(STATE.basketKey, STATE.city);
            if (!visible.length) {
                svg.appendChild(svgEl('text', {
                    x: width / 2, y: height / 2, 'text-anchor': 'middle', fill: '#94a3b8', 'font-size': 13
                }, 'No hay datos de evolución para el período y ciudad seleccionados.'));
                return;
            }
            const defs = [
                { key: 'max', label: 'Máximo', color: '#ef4444', css: 'line-max' },
                { key: 'min', label: 'Mínimo Óptimo', color: '#22c55e', css: 'line-min' },
                { key: 'best_store_total', label: 'Mejor Comercio', color: '#f59e0b', css: 'line-best-store' },
                { key: 'ref', label: 'Referencia', color: '#38bdf8', css: 'line-ref' }
            ];
            defs.forEach(d => {
                if (!STATE.seriesVisible[d.key]) return;
                const pts = visible
                    .filter(r => r[d.key] !== null && r[d.key] !== undefined && Number.isFinite(r[d.key]))
                    .map(r => ({ ts: r.ts, date: r.date, rawVal: r[d.key], record: r }));
                if (!pts.length) return;
                const base = pts[0].rawVal;
                pts.forEach(p => {
                    p.val = (base100 && base > 0) ? (p.rawVal / base) * 100 : p.rawVal;
                });
                activeSeries.push({
                    id: d.key,
                    label: d.label,
                    color: d.color,
                    css: d.css,
                    baseVal: base,
                    points: pts
                });
            });
        } else {
            const cityMap = RAW_DATA.trends[STATE.basketKey] || {};
            const availCities = RAW_DATA.cities.filter(c => cityMap[c] && cityMap[c].length);
            availCities.forEach((cityName, idx) => {
                if (!STATE.compareCities.has(cityName)) return;
                const vis = getVisibleSeries(STATE.basketKey, cityName)
                    .filter(r => r.ref !== null && r.ref !== undefined && Number.isFinite(r.ref));
                if (!vis.length) return;
                const base = vis[0].ref;
                const pts = vis.map(r => ({
                    ts: r.ts,
                    date: r.date,
                    rawVal: r.ref,
                    val: (base100 && base > 0) ? (r.ref / base) * 100 : r.ref,
                    record: r
                }));
                activeSeries.push({
                    id: 'city_' + cityName,
                    label: cityName,
                    color: CITY_PALETTE[idx % CITY_PALETTE.length],
                    css: 'line-city',
                    baseVal: base,
                    points: pts
                });
            });
        }

        if (!activeSeries.length) {
            svg.appendChild(svgEl('text', {
                x: width / 2, y: height / 2, 'text-anchor': 'middle', fill: '#94a3b8', 'font-size': 13
            }, 'Activá al menos una serie o ciudad para visualizar el gráfico.'));
            return;
        }

        // Determine X domain & Y domain
        let minTs = Number.isFinite(STATE.viewStartTs) ? STATE.viewStartTs : Infinity;
        let maxTs = Number.isFinite(STATE.viewEndTs) ? STATE.viewEndTs : -Infinity;
        let rawYMin = Infinity;
        let rawYMax = -Infinity;
        const uniqueDatesMap = new Map();

        activeSeries.forEach(s => {
            s.points.forEach(p => {
                if (!Number.isFinite(STATE.viewStartTs) && p.ts < minTs) minTs = p.ts;
                if (!Number.isFinite(STATE.viewEndTs) && p.ts > maxTs) maxTs = p.ts;
                if (p.val < rawYMin) rawYMin = p.val;
                if (p.val > rawYMax) rawYMax = p.val;
                if (!uniqueDatesMap.has(p.ts)) uniqueDatesMap.set(p.ts, p.date);
            });
        });

        const padRatio = 0.06;
        const spanY = rawYMax - rawYMin;
        const yPad = spanY > 0 ? spanY * padRatio : (Math.abs(rawYMax) * 0.04 || 10);
        const yAxisInfo = computeNiceNumericTicks(
            Math.max(base100 ? 0 : 0, rawYMin - yPad),
            rawYMax + yPad,
            5
        );
        const yMin = yAxisInfo.min;
        const yMax = yAxisInfo.max;

        const getX = ts => {
            if (maxTs <= minTs) return padLeft + plotW / 2;
            return padLeft + ((ts - minTs) / (maxTs - minTs)) * plotW;
        };
        const getY = val => {
            if (yMax <= yMin) return padTop + plotH / 2;
            return padTop + plotH - ((val - yMin) / (yMax - yMin)) * plotH;
        };
        const invertX = px => {
            if (maxTs <= minTs) return minTs;
            const frac = Math.max(0, Math.min(1, (px - padLeft) / plotW));
            return minTs + frac * (maxTs - minTs);
        };

        // Clip path for plot area
        const clipId = 'plot-clip-main';
        const defs = svgEl('defs');
        const clipPath = svgEl('clipPath', { id: clipId });
        clipPath.appendChild(svgEl('rect', { x: padLeft, y: padTop - 4, width: plotW, height: plotH + 8 }));
        defs.appendChild(clipPath);
        svg.appendChild(defs);

        // Horizontal Y grid & labels
        const gridY = svgEl('g', { class: 'chart-grid' });
        const axisY = svgEl('g', { class: 'chart-axis' });
        yAxisInfo.ticks.forEach(tv => {
            const y = getY(tv);
            if (y < padTop - 2 || y > padTop + plotH + 2) return;
            gridY.appendChild(svgEl('line', { x1: padLeft, x2: padLeft + plotW, y1: y, y2: y }));
            const lblText = base100 ? tv.toFixed(1) : formatCompactARS(tv);
            axisY.appendChild(svgEl('text', {
                x: padLeft - 10, y: y + 4, 'text-anchor': 'end'
            }, lblText));
        });
        svg.appendChild(gridY);

        // Reference baseline at 100 in Base-100 mode
        if (base100 && yMin <= 100 && yMax >= 100) {
            const y100 = getY(100);
            svg.appendChild(svgEl('line', {
                x1: padLeft, x2: padLeft + plotW, y1: y100, y2: y100,
                stroke: '#64748b', 'stroke-width': 1.2, 'stroke-dasharray': '6 3'
            }));
        }

        // Adaptive X-Axis ticks & subtle vertical gridlines (NEVER overlapping!)
        const xTicks = computeTimeTicks(minTs, maxTs, plotW, width < 560 ? 78 : 92);
        const gridX = svgEl('g', { class: 'chart-grid-x' });
        const axisX = svgEl('g', { class: 'chart-axis' });
        axisX.appendChild(svgEl('line', {
            x1: padLeft, x2: padLeft + plotW, y1: padTop + plotH, y2: padTop + plotH
        }));
        axisY.appendChild(svgEl('line', {
            x1: padLeft, x2: padLeft, y1: padTop, y2: padTop + plotH
        }));

        xTicks.forEach(tk => {
            const x = getX(tk.ts);
            gridX.appendChild(svgEl('line', { x1: x, x2: x, y1: padTop, y2: padTop + plotH }));
            axisX.appendChild(svgEl('line', { x1: x, x2: x, y1: padTop + plotH, y2: padTop + plotH + 5 }));
            let anchor = 'middle';
            if (x - padLeft < 28) anchor = 'start';
            else if (padLeft + plotW - x < 28) anchor = 'end';
            axisX.appendChild(svgEl('text', {
                x: x, y: padTop + plotH + 20, 'text-anchor': anchor
            }, tk.label));
        });
        svg.appendChild(gridX);
        svg.appendChild(axisY);
        svg.appendChild(axisX);

        // Plot group (clipped)
        const plotG = svgEl('g', { 'clip-path': `url(#${clipId})` });

        // Min-Max shaded band in detail mode (ARS mode)
        if (STATE.chartView === 'detail' && !base100 && STATE.seriesVisible.min && STATE.seriesVisible.max) {
            const visible = getVisibleSeries(STATE.basketKey, STATE.city)
                .filter(r => Number.isFinite(r.min) && Number.isFinite(r.max));
            if (visible.length >= 2) {
                let dArea = `M ${getX(visible[0].ts)} ${getY(visible[0].max)}`;
                for (let i = 1; i < visible.length; i++) {
                    dArea += ` L ${getX(visible[i].ts)} ${getY(visible[i].max)}`;
                }
                for (let i = visible.length - 1; i >= 0; i--) {
                    dArea += ` L ${getX(visible[i].ts)} ${getY(visible[i].min)}`;
                }
                dArea += ' Z';
                plotG.appendChild(svgEl('path', { d: dArea, class: 'area-spread' }));
            }
        }

        // Draw series lines (+ subtle point markers when zoomed in <= 35 pts)
        const showStaticDots = uniqueDatesMap.size <= 35;
        activeSeries.forEach(s => {
            if (s.points.length >= 2) {
                const dPath = s.points.map((p, idx) =>
                    `${idx === 0 ? 'M' : 'L'} ${getX(p.ts).toFixed(2)} ${getY(p.val).toFixed(2)}`
                ).join(' ');
                const pathAttrs = { d: dPath, class: s.css };
                if (s.css === 'line-city') pathAttrs.stroke = s.color;
                plotG.appendChild(svgEl('path', pathAttrs));
            }
            if (showStaticDots || s.points.length === 1) {
                const radius = s.points.length === 1 ? 5 : 2.6;
                s.points.forEach(p => {
                    plotG.appendChild(svgEl('circle', {
                        cx: getX(p.ts).toFixed(2),
                        cy: getY(p.val).toFixed(2),
                        r: radius,
                        fill: s.color,
                        opacity: s.id === 'ref' || s.css === 'line-city' ? 0.95 : 0.7
                    }));
                });
            }
        });

        svg.appendChild(plotG);

        // Crosshair, hover dots & drag-zoom selection overlay
        const hoverG = svgEl('g', { style: 'display:none; pointer-events:none;' });
        const crosshair = svgEl('line', {
            x1: padLeft, x2: padLeft, y1: padTop, y2: padTop + plotH, class: 'crosshair-line'
        });
        hoverG.appendChild(crosshair);
        const hoverDotsG = svgEl('g');
        hoverG.appendChild(hoverDotsG);
        svg.appendChild(hoverG);

        const brushRect = svgEl('rect', {
            x: 0, y: padTop, width: 0, height: plotH, class: 'zoom-brush-rect', style: 'display:none;'
        });
        svg.appendChild(brushRect);

        // Sorted unique timestamps for fast nearest-date snapping
        const sortedTimestamps = Array.from(uniqueDatesMap.keys()).sort((a, b) => a - b);
        const seriesByTs = activeSeries.map(s => {
            const map = new Map();
            s.points.forEach(p => map.set(p.ts, p));
            return { meta: s, map: map };
        });

        function findNearestTs(targetTs) {
            if (!sortedTimestamps.length) return null;
            let lo = 0;
            let hi = sortedTimestamps.length - 1;
            while (lo < hi) {
                const mid = (lo + hi) >> 1;
                if (sortedTimestamps[mid] < targetTs) lo = mid + 1;
                else hi = mid;
            }
            if (lo > 0 && Math.abs(sortedTimestamps[lo - 1] - targetTs) < Math.abs(sortedTimestamps[lo] - targetTs)) {
                return sortedTimestamps[lo - 1];
            }
            return sortedTimestamps[lo];
        }

        function updateHoverAtClientPos(clientX, clientY) {
            const rect = svg.getBoundingClientRect();
            const px = clientX - rect.left;
            const py = clientY - rect.top;
            if (px < padLeft || px > padLeft + plotW || py < padTop || py > padTop + plotH) {
                hoverG.style.display = 'none';
                tooltip.style.display = 'none';
                return null;
            }

            const targetTs = invertX(px);
            const snapTs = findNearestTs(targetTs);
            if (snapTs === null) return null;

            const snapX = getX(snapTs);
            const iso = uniqueDatesMap.get(snapTs) || formatIsoUTC(snapTs);
            crosshair.setAttribute('x1', snapX.toFixed(2));
            crosshair.setAttribute('x2', snapX.toFixed(2));
            hoverDotsG.innerHTML = '';

            let rowsHtml = '';
            let metaRecord = null;
            seriesByTs.forEach(entry => {
                const pt = entry.map.get(snapTs);
                if (!pt) return;
                if (entry.meta.id === 'ref' || !metaRecord) metaRecord = pt.record;
                const cy = getY(pt.val);
                hoverDotsG.appendChild(svgEl('circle', {
                    cx: snapX.toFixed(2), cy: cy.toFixed(2), r: 6.5,
                    fill: entry.meta.color, opacity: 0.25
                }));
                hoverDotsG.appendChild(svgEl('circle', {
                    cx: snapX.toFixed(2), cy: cy.toFixed(2), r: 4,
                    fill: entry.meta.color, stroke: '#0f172a', 'stroke-width': 1.5
                }));

                const valStr = base100
                    ? `${pt.val.toFixed(2)} (${formatARS(pt.rawVal)})`
                    : formatARS(pt.rawVal);
                rowsHtml += `
                    <div class="tt-row">
                        <span class="tt-label"><span class="tt-dot" style="background:${entry.meta.color}"></span>${escapeHtml(entry.meta.label)}</span>
                        <span class="tt-val">${valStr}</span>
                    </div>`;
            });

            let metaHtml = '';
            if (STATE.chartView === 'detail' && metaRecord) {
                const firstRef = activeSeries.find(s => s.id === 'ref');
                let winPct = null;
                if (firstRef && firstRef.baseVal > 0 && metaRecord.ref) {
                    winPct = ((metaRecord.ref - firstRef.baseVal) / firstRef.baseVal) * 100;
                }
                metaHtml = `<div class="tt-meta">
                    <div>Var. día: <strong>${formatPct(metaRecord.change_prev_pct)}</strong> · Ventana: <strong>${formatPct(winPct)}</strong></div>
                    <div>Mejor súper: <strong>${escapeHtml(metaRecord.best_store_label || 'N/D')}</strong></div>
                    <div>Dispersión: <strong>${metaRecord.dispersion_pct !== null && metaRecord.dispersion_pct !== undefined ? metaRecord.dispersion_pct.toFixed(1) + '%' : '-'}</strong> · Cobertura: <strong>${metaRecord.matched_items}/${metaRecord.requested_items}</strong></div>
                </div>`;
            }

            tooltip.innerHTML = `
                <div class="tt-header">
                    <span>${escapeHtml(formatFullDateEs(iso))}</span>
                    <span class="font-mono" style="color:var(--text-muted);font-size:0.72rem;">${escapeHtml(iso)}</span>
                </div>
                ${rowsHtml}
                ${metaHtml}
            `;
            hoverG.style.display = 'block';
            tooltip.style.display = 'block';

            // Smart edge-aware positioning so tooltip never overflows container
            const ttW = tooltip.offsetWidth || 230;
            const ttH = tooltip.offsetHeight || 130;
            let left = snapX + 16;
            if (left + ttW > width - 8) left = snapX - ttW - 16;
            if (left < 8) left = 8;
            let top = Math.max(8, Math.min(height - ttH - 8, py - ttH / 2));
            tooltip.style.left = `${left}px`;
            tooltip.style.top = `${top}px`;

            return iso;
        }

        // Interactive Pointer Overlay (drag-to-zoom, pan, wheel zoom, dblclick reset, click highlight)
        let dragState = null;
        const overlay = svgEl('rect', {
            x: padLeft,
            y: padTop,
            width: plotW,
            height: plotH,
            fill: 'transparent',
            style: `cursor: ${STATE.dragMode === 'pan' ? 'grab' : 'crosshair'};`
        });

        overlay.addEventListener('pointerdown', e => {
            if (e.button !== 0) return;
            overlay.setPointerCapture(e.pointerId);
            const rect = svg.getBoundingClientRect();
            const startX = Math.max(padLeft, Math.min(padLeft + plotW, e.clientX - rect.left));
            const mode = (STATE.dragMode === 'pan' || e.shiftKey) ? 'pan' : 'zoom';
            dragState = {
                mode: mode,
                startX: startX,
                curX: startX,
                initStartTs: STATE.viewStartTs,
                initEndTs: STATE.viewEndTs,
                moved: false
            };
            if (mode === 'pan') overlay.style.cursor = 'grabbing';
        });

        overlay.addEventListener('pointermove', e => {
            const rect = svg.getBoundingClientRect();
            const curX = Math.max(padLeft, Math.min(padLeft + plotW, e.clientX - rect.left));
            if (dragState) {
                const dx = curX - dragState.startX;
                if (Math.abs(dx) > 4) dragState.moved = true;

                if (dragState.mode === 'zoom') {
                    hoverG.style.display = 'none';
                    tooltip.style.display = 'none';
                    const x0 = Math.min(dragState.startX, curX);
                    const w = Math.abs(curX - dragState.startX);
                    brushRect.setAttribute('x', x0.toFixed(1));
                    brushRect.setAttribute('width', w.toFixed(1));
                    brushRect.style.display = w > 4 ? 'block' : 'none';
                } else if (dragState.mode === 'pan' && dragState.moved) {
                    const span = dragState.initEndTs - dragState.initStartTs;
                    const dt = -(dx / plotW) * span;
                    let ns = dragState.initStartTs + dt;
                    let ne = dragState.initEndTs + dt;
                    if (ns < STATE.fullMinTs) {
                        ne += (STATE.fullMinTs - ns);
                        ns = STATE.fullMinTs;
                    }
                    if (ne > STATE.fullMaxTs) {
                        ns -= (ne - STATE.fullMaxTs);
                        ne = STATE.fullMaxTs;
                    }
                    STATE.viewStartTs = Math.max(STATE.fullMinTs, Math.round(ns));
                    STATE.viewEndTs = Math.min(STATE.fullMaxTs, Math.round(ne));
                    STATE.activePreset = 'custom';
                    syncDateInputsFromState();
                    updateKPICards();
                    renderTimeSeriesChart();
                    renderOverviewBrush();
                }
                return;
            }
            updateHoverAtClientPos(e.clientX, e.clientY);
        });

        overlay.addEventListener('pointerup', e => {
            if (!dragState) return;
            const st = dragState;
            dragState = null;
            brushRect.style.display = 'none';
            overlay.style.cursor = STATE.dragMode === 'pan' ? 'grab' : 'crosshair';

            if (!st.moved) {
                // Click on point -> highlight that date in History table
                const clickedIso = updateHoverAtClientPos(e.clientX, e.clientY);
                if (clickedIso) {
                    STATE.highlightedDate = clickedIso;
                    renderHistoryTable();
                }
                return;
            }
            if (st.mode === 'zoom') {
                const rect = svg.getBoundingClientRect();
                const endX = Math.max(padLeft, Math.min(padLeft + plotW, e.clientX - rect.left));
                const x0 = Math.min(st.startX, endX);
                const x1 = Math.max(st.startX, endX);
                if (x1 - x0 >= 8) {
                    setViewWindow(invertX(x0), invertX(x1), 'custom');
                }
            } else {
                renderHistoryTable();
            }
        });

        overlay.addEventListener('pointerleave', () => {
            if (!dragState) {
                hoverG.style.display = 'none';
                tooltip.style.display = 'none';
            }
        });

        overlay.addEventListener('dblclick', e => {
            e.preventDefault();
            applyRangePreset('all');
        });

        overlay.addEventListener('wheel', e => {
            e.preventDefault();
            const rect = svg.getBoundingClientRect();
            const px = Math.max(padLeft, Math.min(padLeft + plotW, e.clientX - rect.left));
            const anchorTs = invertX(px);
            const factor = e.deltaY < 0 ? 0.72 : 1.38;
            zoomByFactor(factor, anchorTs);
        }, { passive: false });

        svg.appendChild(overlay);
    }

    // -------------------------------------------------------------------------
    // Overview Brush / Minimap Slider
    // -------------------------------------------------------------------------

    function renderOverviewBrush() {
        const svg = document.getElementById('svg-overview-brush');
        const container = document.getElementById('overview-brush-container');
        if (!svg || !container) return;
        svg.innerHTML = '';

        const allSeries = getCitySeriesRaw(STATE.basketKey, STATE.city)
            .filter(r => Number.isFinite(r.ref));
        if (allSeries.length < 2 || !Number.isFinite(STATE.fullMinTs) || STATE.fullMaxTs <= STATE.fullMinTs) {
            container.style.display = 'none';
            return;
        }
        container.style.display = 'block';

        const width = Math.max(320, Math.floor(container.clientWidth || 960));
        const height = 66;
        svg.setAttribute('viewBox', `0 0 ${width} ${height}`);

        const padLeft = width < 520 ? 64 : 84;
        const padRight = 24;
        const padTop = 8;
        const padBottom = 18;
        const plotW = Math.max(80, width - padLeft - padRight);
        const plotH = height - padTop - padBottom;

        const minTs = STATE.fullMinTs;
        const maxTs = STATE.fullMaxTs;
        const vals = allSeries.map(r => r.ref);
        const minV = Math.min(...vals) * 0.985;
        const maxV = Math.max(...vals) * 1.015;

        const getX = ts => padLeft + ((ts - minTs) / (maxTs - minTs)) * plotW;
        const getY = v => padTop + plotH - ((v - minV) / Math.max(1, maxV - minV)) * plotH;
        const invertX = px => minTs + Math.max(0, Math.min(1, (px - padLeft) / plotW)) * (maxTs - minTs);

        // Mini trend line + filled area
        let dLine = '';
        allSeries.forEach((p, i) => {
            dLine += `${i === 0 ? 'M' : 'L'} ${getX(p.ts).toFixed(1)} ${getY(p.ref).toFixed(1)} `;
        });
        const dArea = `${dLine} L ${getX(allSeries[allSeries.length - 1].ts).toFixed(1)} ${padTop + plotH} L ${getX(allSeries[0].ts).toFixed(1)} ${padTop + plotH} Z`;
        svg.appendChild(svgEl('path', { d: dArea, class: 'overview-area' }));
        svg.appendChild(svgEl('path', { d: dLine, class: 'overview-line' }));

        // Sparse date ticks inside minimap footer
        const miniTicks = computeTimeTicks(minTs, maxTs, plotW, 130);
        miniTicks.forEach(tk => {
            const x = getX(tk.ts);
            svg.appendChild(svgEl('text', {
                x: x, y: height - 4, 'text-anchor': 'middle', fill: '#64748b', 'font-size': 9.5
            }, tk.label));
        });

        const winX0 = getX(STATE.viewStartTs);
        const winX1 = getX(STATE.viewEndTs);
        const winW = Math.max(8, winX1 - winX0);

        // Dim masks outside selection
        svg.appendChild(svgEl('rect', {
            x: padLeft, y: padTop, width: Math.max(0, winX0 - padLeft), height: plotH, class: 'overview-mask'
        }));
        svg.appendChild(svgEl('rect', {
            x: winX0 + winW, y: padTop, width: Math.max(0, (padLeft + plotW) - (winX0 + winW)), height: plotH, class: 'overview-mask'
        }));

        // Draggable window + left/right handles
        const winRect = svgEl('rect', {
            x: winX0, y: padTop, width: winW, height: plotH, class: 'overview-window'
        });
        const leftHandle = svgEl('rect', {
            x: winX0 - 4, y: padTop + 5, width: 8, height: plotH - 10, class: 'overview-handle'
        });
        const rightHandle = svgEl('rect', {
            x: winX0 + winW - 4, y: padTop + 5, width: 8, height: plotH - 10, class: 'overview-handle'
        });
        svg.appendChild(winRect);
        svg.appendChild(leftHandle);
        svg.appendChild(rightHandle);

        function attachBrushDrag(el, action) {
            el.addEventListener('pointerdown', e => {
                e.preventDefault();
                e.stopPropagation();
                el.setPointerCapture(e.pointerId);
                const rect = svg.getBoundingClientRect();
                const startPx = e.clientX - rect.left;
                const initStart = STATE.viewStartTs;
                const initEnd = STATE.viewEndTs;
                const initSpan = initEnd - initStart;

                function onMove(ev) {
                    const curPx = ev.clientX - rect.left;
                    const dt = ((curPx - startPx) / plotW) * (maxTs - minTs);
                    let ns = initStart;
                    let ne = initEnd;
                    if (action === 'move') {
                        ns = initStart + dt;
                        ne = initEnd + dt;
                        if (ns < minTs) { ns = minTs; ne = minTs + initSpan; }
                        if (ne > maxTs) { ne = maxTs; ns = maxTs - initSpan; }
                    } else if (action === 'left') {
                        ns = Math.min(initEnd - DAY_MS, Math.max(minTs, initStart + dt));
                    } else if (action === 'right') {
                        ne = Math.max(initStart + DAY_MS, Math.min(maxTs, initEnd + dt));
                    }
                    setViewWindow(ns, ne, 'custom');
                }
                function onUp() {
                    el.removeEventListener('pointermove', onMove);
                    el.removeEventListener('pointerup', onUp);
                }
                el.addEventListener('pointermove', onMove);
                el.addEventListener('pointerup', onUp);
            });
        }

        attachBrushDrag(winRect, 'move');
        attachBrushDrag(leftHandle, 'left');
        attachBrushDrag(rightHandle, 'right');

        // Click outside active window to jump centered there
        svg.addEventListener('pointerdown', e => {
            if (e.target === winRect || e.target === leftHandle || e.target === rightHandle) return;
            const rect = svg.getBoundingClientRect();
            const clickTs = invertX(e.clientX - rect.left);
            const halfSpan = (STATE.viewEndTs - STATE.viewStartTs) / 2;
            setViewWindow(clickTs - halfSpan, clickTs + halfSpan, 'custom');
        });
    }

    // -------------------------------------------------------------------------
    // Tab 1: Interactive City Comparison Chart & Table
    // -------------------------------------------------------------------------

    function renderCityComparison() {
        const comp = RAW_DATA.city_comparisons[STATE.basketKey];
        const tbody = document.querySelector('#tbl-city-comparison tbody');
        const chartBox = document.getElementById('city-chart-box');
        const svg = document.getElementById('svg-city-comparison');
        const tooltip = document.getElementById('city-chart-tooltip');
        tbody.innerHTML = '';
        svg.innerHTML = '';
        tooltip.style.display = 'none';

        if (!comp || !comp.rows || !comp.rows.length) {
            chartBox.style.display = 'none';
            tbody.innerHTML = '<tr><td colspan="9" class="empty-state">No hay evaluaciones comparativas.</td></tr>';
            return;
        }
        chartBox.style.display = 'block';

        const rows = [...comp.rows];
        rows.sort((a, b) => {
            if (STATE.citySort === 'ref_asc') return (a.ref || Infinity) - (b.ref || Infinity);
            if (STATE.citySort === 'ref_desc') return (b.ref || 0) - (a.ref || 0);
            if (STATE.citySort === 'disp_desc') return (b.dispersion_pct || -1) - (a.dispersion_pct || -1);
            return a.city.localeCompare(b.city, 'es');
        });

        // Interactive SVG horizontal range + reference chart
        const validRows = rows.filter(r => Number.isFinite(r.ref));
        if (validRows.length) {
            const width = Math.max(360, Math.floor(chartBox.clientWidth - 32 || 900));
            const rowH = 34;
            const padTop = 26;
            const padBottom = 30;
            const padLeft = width < 560 ? 130 : 175;
            const padRight = 95;
            const plotW = Math.max(100, width - padLeft - padRight);
            const height = padTop + validRows.length * rowH + padBottom;
            svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
            svg.setAttribute('height', String(height));

            const allVals = [];
            validRows.forEach(r => {
                if (r.min) allVals.push(r.min);
                if (r.ref) allVals.push(r.ref);
                if (r.max) allVals.push(r.max);
                if (r.best_store_total) allVals.push(r.best_store_total);
            });
            if (comp.regional_reference) allVals.push(comp.regional_reference);

            const xAxisInfo = computeNiceNumericTicks(Math.min(...allVals) * 0.95, Math.max(...allVals) * 1.03, 5);
            const getX = v => padLeft + ((v - xAxisInfo.min) / Math.max(1, xAxisInfo.max - xAxisInfo.min)) * plotW;

            // X grid + ticks
            const gridG = svgEl('g', { class: 'chart-grid' });
            const axisG = svgEl('g', { class: 'chart-axis' });
            xAxisInfo.ticks.forEach(tv => {
                const x = getX(tv);
                gridG.appendChild(svgEl('line', { x1: x, x2: x, y1: padTop, y2: height - padBottom }));
                axisG.appendChild(svgEl('text', {
                    x: x, y: height - 10, 'text-anchor': 'middle', 'font-size': 10
                }, formatCompactARS(tv)));
            });
            svg.appendChild(gridG);
            svg.appendChild(axisG);

            // Provincial Reference Benchmark vertical dashed line
            if (comp.regional_reference) {
                const rx = getX(comp.regional_reference);
                svg.appendChild(svgEl('line', {
                    x1: rx, x2: rx, y1: padTop - 6, y2: height - padBottom,
                    stroke: '#f59e0b', 'stroke-width': 1.6, 'stroke-dasharray': '5 3'
                }));
                svg.appendChild(svgEl('text', {
                    x: rx, y: 14, 'text-anchor': 'middle', fill: '#f59e0b', 'font-size': 10.5, 'font-weight': 700
                }, `Ref. Provincial: ${formatARS(comp.regional_reference)}`));
            }

            validRows.forEach((r, idx) => {
                const yMid = padTop + idx * rowH + rowH / 2;
                const isSelected = r.city.toLowerCase() === STATE.city.toLowerCase();
                const barColor = !r.is_complete ? '#64748b' : (isSelected ? '#38bdf8' : '#0284c7');

                // Interactive row hit area
                const hit = svgEl('rect', {
                    x: 0, y: padTop + idx * rowH, width: width, height: rowH, class: 'subchart-row-hit'
                });
                hit.addEventListener('mouseenter', () => {
                    tooltip.innerHTML = `
                        <div class="tt-header"><span>${escapeHtml(r.city)}</span><span>#${r.rank || '-'}</span></div>
                        <div class="tt-row"><span class="tt-label">Referencia</span><span class="tt-val" style="color:#38bdf8">${formatARS(r.ref)}</span></div>
                        <div class="tt-row"><span class="tt-label">Mínimo óptimo</span><span class="tt-val" style="color:#22c55e">${formatARS(r.min)}</span></div>
                        <div class="tt-row"><span class="tt-label">Máximo</span><span class="tt-val" style="color:#ef4444">${formatARS(r.max)}</span></div>
                        <div class="tt-row"><span class="tt-label">Brecha vs Región</span><span class="tt-val">${formatPct(r.gap_vs_regional_pct)}</span></div>
                        <div class="tt-meta">Mejor súper: <strong>${escapeHtml(r.best_store_label || 'N/D')}</strong> (${formatARS(r.best_store_total)})<br>Cobertura: ${r.matched_items}/${r.requested_items} · Clic para ver evolución</div>
                    `;
                    tooltip.style.display = 'block';
                });
                hit.addEventListener('mousemove', ev => {
                    const boxRect = chartBox.getBoundingClientRect();
                    const ttW = tooltip.offsetWidth || 220;
                    let lx = ev.clientX - boxRect.left + 14;
                    if (lx + ttW > boxRect.width - 8) lx = ev.clientX - boxRect.left - ttW - 14;
                    tooltip.style.left = Math.max(8, lx) + 'px';
                    tooltip.style.top = Math.max(8, ev.clientY - boxRect.top - 24) + 'px';
                });
                hit.addEventListener('mouseleave', () => { tooltip.style.display = 'none'; });
                hit.addEventListener('click', () => {
                    const selCity = document.getElementById('sel-city');
                    if ([...selCity.options].some(o => o.value === r.city)) {
                        selCity.value = r.city;
                        onCityChanged();
                    }
                });
                svg.appendChild(hit);

                // City label
                svg.appendChild(svgEl('text', {
                    x: padLeft - 10, y: yMid + 4, 'text-anchor': 'end',
                    fill: isSelected ? '#38bdf8' : '#e2e8f0',
                    'font-size': 12, 'font-weight': isSelected ? 700 : 500,
                    style: 'pointer-events:none;'
                }, r.city + (r.is_complete ? '' : ' *')));

                // Min-Max range whisker
                if (Number.isFinite(r.min) && Number.isFinite(r.max)) {
                    const xMin = getX(r.min);
                    const xMax = getX(r.max);
                    svg.appendChild(svgEl('line', {
                        x1: xMin, x2: xMax, y1: yMid, y2: yMid,
                        stroke: '#475569', 'stroke-width': 4, 'stroke-linecap': 'round',
                        style: 'pointer-events:none;'
                    }));
                    svg.appendChild(svgEl('circle', {
                        cx: xMin, cy: yMid, r: 3.5, fill: '#22c55e', style: 'pointer-events:none;'
                    }));
                    svg.appendChild(svgEl('circle', {
                        cx: xMax, cy: yMid, r: 3.5, fill: '#ef4444', style: 'pointer-events:none;'
                    }));
                }

                // Reference marker dot
                const xRef = getX(r.ref);
                svg.appendChild(svgEl('circle', {
                    cx: xRef, cy: yMid, r: isSelected ? 6 : 5, fill: barColor,
                    stroke: '#0f172a', 'stroke-width': 1.5, style: 'pointer-events:none;'
                }));

                // Best single store diamond
                if (Number.isFinite(r.best_store_total)) {
                    const xb = getX(r.best_store_total);
                    svg.appendChild(svgEl('polygon', {
                        points: `${xb},${yMid - 5} ${xb + 5},${yMid} ${xb},${yMid + 5} ${xb - 5},${yMid}`,
                        fill: '#f59e0b', stroke: '#0f172a', 'stroke-width': 1, style: 'pointer-events:none;'
                    }));
                }

                // Value label on right
                svg.appendChild(svgEl('text', {
                    x: width - 8, y: yMid + 4, 'text-anchor': 'end',
                    fill: '#f8fafc', 'font-size': 11.5, 'font-weight': 700,
                    style: 'pointer-events:none;'
                }, formatARS(r.ref)));
            });
        }

        // Table rows
        rows.forEach(r => {
            const tr = document.createElement('tr');
            const gapColor = r.gap_vs_regional_pct > 0 ? 'trend-up' : (r.gap_vs_regional_pct < 0 ? 'trend-down' : '');
            tr.innerHTML = `
                <td class="text-center font-mono">#${r.rank || '-'}</td>
                <td><strong>${escapeHtml(r.city)}</strong></td>
                <td class="text-right"><strong>${formatARS(r.ref)}</strong></td>
                <td class="text-right" style="color:var(--success);">${formatARS(r.min)}</td>
                <td class="text-right" style="color:var(--danger);">${formatARS(r.max)}</td>
                <td class="text-right ${gapColor}">${formatPct(r.gap_vs_regional_pct)}</td>
                <td class="text-right">${formatPct(r.dispersion_pct, false)}</td>
                <td>${r.best_store_label ? escapeHtml(r.best_store_label) : '<span style="color:var(--text-muted)">N/D</span>'}</td>
                <td class="text-center font-mono">${r.matched_items}/${r.requested_items}</td>
            `;
            tbody.appendChild(tr);
        });
    }

    // -------------------------------------------------------------------------
    // Tab 2: Interactive Inflation Drivers Diverging Chart + Sortable Table
    // -------------------------------------------------------------------------

    function renderInflationDrivers() {
        const tbody = document.querySelector('#tbl-drivers tbody');
        const chartBox = document.getElementById('drivers-chart-box');
        const svg = document.getElementById('svg-drivers-chart');
        const tooltip = document.getElementById('drivers-chart-tooltip');
        tbody.innerHTML = '';
        svg.innerHTML = '';
        tooltip.style.display = 'none';

        const rawDrivers = (RAW_DATA.inflation_drivers[STATE.basketKey] || {})[STATE.city] || [];
        if (!rawDrivers.length) {
            chartBox.style.display = 'none';
            tbody.innerHTML = '<tr><td colspan="9" class="empty-state">No hay datos de desglose para esta ciudad.</td></tr>';
            return;
        }

        const q = (STATE.driverSearch || '').trim().toLowerCase();
        let filtered = rawDrivers.filter(d =>
            !q ||
            (d.product_name && d.product_name.toLowerCase().includes(q)) ||
            (d.ean && d.ean.toLowerCase().includes(q))
        );

        // Diverging bar chart (top N by absolute metric)
        const metricKey = STATE.driverMetric === 'change_pct' ? 'change_pct' : 'contribution_pct';
        const metricUnit = STATE.driverMetric === 'change_pct' ? '%' : ' pp';
        const chartItems = [...filtered]
            .filter(d => Number.isFinite(d[metricKey]))
            .sort((a, b) => Math.abs(b[metricKey]) - Math.abs(a[metricKey]))
            .slice(0, STATE.driverLimit || 12);

        if (chartItems.length) {
            chartBox.style.display = 'block';
            const width = Math.max(360, Math.floor(chartBox.clientWidth - 32 || 900));
            const rowH = 28;
            const padTop = 18;
            const padBottom = 26;
            const padLeft = width < 600 ? 150 : 250;
            const padRight = 78;
            const plotW = Math.max(100, width - padLeft - padRight);
            const height = padTop + chartItems.length * rowH + padBottom;
            svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
            svg.setAttribute('height', String(height));

            const vals = chartItems.map(d => d[metricKey]);
            const maxAbs = Math.max(Math.max(...vals.map(Math.abs)), 0.5);
            const hasNeg = vals.some(v => v < 0);
            const minV = hasNeg ? -maxAbs * 1.1 : 0;
            const maxV = maxAbs * 1.1;
            const xInfo = computeNiceNumericTicks(minV, maxV, 5);
            const getX = v => padLeft + ((v - xInfo.min) / Math.max(0.001, xInfo.max - xInfo.min)) * plotW;
            const zeroX = getX(0);

            const gridG = svgEl('g', { class: 'chart-grid' });
            const axisG = svgEl('g', { class: 'chart-axis' });
            xInfo.ticks.forEach(tv => {
                const x = getX(tv);
                gridG.appendChild(svgEl('line', { x1: x, x2: x, y1: padTop, y2: height - padBottom }));
                axisG.appendChild(svgEl('text', {
                    x: x, y: height - 8, 'text-anchor': 'middle', 'font-size': 10
                }, `${tv > 0 ? '+' : ''}${tv.toFixed(1)}${metricUnit}`));
            });
            svg.appendChild(gridG);
            svg.appendChild(axisG);
            svg.appendChild(svgEl('line', {
                x1: zeroX, x2: zeroX, y1: padTop, y2: height - padBottom,
                stroke: '#64748b', 'stroke-width': 1.2
            }));

            chartItems.forEach((d, idx) => {
                const yTop = padTop + idx * rowH;
                const yMid = yTop + rowH / 2;
                const val = d[metricKey];
                const barX = Math.min(zeroX, getX(val));
                const barW = Math.max(2, Math.abs(getX(val) - zeroX));
                const color = val > 0 ? '#ef4444' : (val < 0 ? '#22c55e' : '#64748b');

                const hit = svgEl('rect', { x: 0, y: yTop, width: width, height: rowH, class: 'subchart-row-hit' });
                hit.addEventListener('mouseenter', () => {
                    tooltip.innerHTML = `
                        <div class="tt-header"><span>${escapeHtml(d.product_name)}</span></div>
                        <div class="tt-row"><span class="tt-label">Inicial → Actual</span><span class="tt-val">${formatARS(d.initial_price)} → ${formatARS(d.latest_price)}</span></div>
                        <div class="tt-row"><span class="tt-label">Variación unitaria</span><span class="tt-val" style="color:${color}">${formatPct(d.change_pct)}</span></div>
                        <div class="tt-row"><span class="tt-label">Aporte a canasta</span><span class="tt-val" style="color:${color}">${formatPct(d.contribution_pct)}</span></div>
                        <div class="tt-meta">Peso: ${formatPct(d.weight_pct, false)} · Dispersión: ${formatPct(d.latest_dispersion_pct, false)} · EAN: ${escapeHtml(d.ean)}</div>
                    `;
                    tooltip.style.display = 'block';
                });
                hit.addEventListener('mousemove', ev => {
                    const boxRect = chartBox.getBoundingClientRect();
                    const ttW = tooltip.offsetWidth || 240;
                    let lx = ev.clientX - boxRect.left + 14;
                    if (lx + ttW > boxRect.width - 8) lx = ev.clientX - boxRect.left - ttW - 14;
                    tooltip.style.left = Math.max(8, lx) + 'px';
                    tooltip.style.top = Math.max(8, ev.clientY - boxRect.top - 24) + 'px';
                });
                hit.addEventListener('mouseleave', () => { tooltip.style.display = 'none'; });
                svg.appendChild(hit);

                const maxChars = width < 600 ? 22 : 36;
                const shortName = d.product_name.length > maxChars
                    ? d.product_name.slice(0, maxChars - 1) + '…'
                    : d.product_name;
                svg.appendChild(svgEl('text', {
                    x: padLeft - 10, y: yMid + 4, 'text-anchor': 'end', fill: '#e2e8f0', 'font-size': 11,
                    style: 'pointer-events:none;'
                }, shortName));

                svg.appendChild(svgEl('rect', {
                    x: barX, y: yTop + 6, width: barW, height: rowH - 12, rx: 3, fill: color,
                    opacity: 0.88, style: 'pointer-events:none;'
                }));

                svg.appendChild(svgEl('text', {
                    x: width - 6, y: yMid + 4, 'text-anchor': 'end',
                    fill: color, 'font-size': 11, 'font-weight': 700, style: 'pointer-events:none;'
                }, `${val > 0 ? '+' : ''}${val.toFixed(2)}${metricUnit}`));
            });
        } else {
            chartBox.style.display = 'none';
        }

        // Sort table
        const sk = STATE.driverSort.key;
        const sd = STATE.driverSort.dir;
        filtered.sort((a, b) => {
            const va = a[sk];
            const vb = b[sk];
            if (typeof va === 'string' || typeof vb === 'string') {
                return sd * String(va || '').localeCompare(String(vb || ''), 'es');
            }
            return sd * ((va ?? -Infinity) - (vb ?? -Infinity));
        });

        updateSortHeaders('tbl-drivers', sk, sd);

        if (!filtered.length) {
            tbody.innerHTML = '<tr><td colspan="9" class="empty-state">Ningún artículo coincide con el filtro.</td></tr>';
            return;
        }

        filtered.forEach(d => {
            const tr = document.createElement('tr');
            const changeColor = d.cost_change > 0 ? 'trend-up' : (d.cost_change < 0 ? 'trend-down' : '');
            tr.innerHTML = `
                <td class="font-mono">${escapeHtml(d.ean)}</td>
                <td><strong>${escapeHtml(d.product_name)}</strong></td>
                <td class="text-center font-mono">${d.quantity}</td>
                <td class="text-right">${formatARS(d.initial_price)}</td>
                <td class="text-right"><strong>${formatARS(d.latest_price)}</strong></td>
                <td class="text-right ${changeColor}">${formatPct(d.change_pct)}</td>
                <td class="text-right ${changeColor}">${formatPct(d.contribution_pct)}</td>
                <td class="text-right">${formatPct(d.weight_pct, false)}</td>
                <td class="text-right">${formatPct(d.latest_dispersion_pct, false)}</td>
            `;
            tbody.appendChild(tr);
        });
    }

    // -------------------------------------------------------------------------
    // Tab 3: Interactive Store Rankings Chart + Sortable Table
    // -------------------------------------------------------------------------

    function renderStoreRankings() {
        const allRankings = RAW_DATA.store_rankings[STATE.basketKey] || [];
        const tbody = document.querySelector('#tbl-stores tbody');
        const chartBox = document.getElementById('stores-chart-box');
        const svg = document.getElementById('svg-stores-chart');
        const tooltip = document.getElementById('stores-chart-tooltip');
        tbody.innerHTML = '';
        svg.innerHTML = '';
        tooltip.style.display = 'none';

        let rankings = STATE.storeScope === 'city'
            ? allRankings.filter(r => r.city.toLowerCase() === STATE.city.toLowerCase())
            : [...allRankings];

        if (!rankings.length && STATE.storeScope === 'city' && allRankings.length) {
            // Gracefully show message if active city has 0 complete stores
            chartBox.style.display = 'none';
            tbody.innerHTML = `<tr><td colspan="5" class="empty-state">No hay comercios con 100% de la canasta en ${escapeHtml(STATE.city)}. Probá "Todas las ciudades".</td></tr>`;
            return;
        }
        if (!rankings.length) {
            chartBox.style.display = 'none';
            tbody.innerHTML = '<tr><td colspan="5" class="empty-state">No hay registros de supermercados para esta canasta.</td></tr>';
            return;
        }

        const topChart = [...rankings].sort((a, b) => b.share_pct - a.share_pct).slice(0, 14);
        chartBox.style.display = 'block';
        const width = Math.max(360, Math.floor(chartBox.clientWidth - 32 || 900));
        const rowH = 30;
        const padTop = 16;
        const padBottom = 26;
        const padLeft = width < 600 ? 160 : 265;
        const padRight = 96;
        const plotW = Math.max(100, width - padLeft - padRight);
        const height = padTop + topChart.length * rowH + padBottom;
        svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
        svg.setAttribute('height', String(height));

        const getX = pct => padLeft + (Math.min(100, Math.max(0, pct)) / 100) * plotW;
        const gridG = svgEl('g', { class: 'chart-grid' });
        const axisG = svgEl('g', { class: 'chart-axis' });
        [0, 25, 50, 75, 100].forEach(p => {
            const x = getX(p);
            gridG.appendChild(svgEl('line', { x1: x, x2: x, y1: padTop, y2: height - padBottom }));
            axisG.appendChild(svgEl('text', { x: x, y: height - 8, 'text-anchor': 'middle', 'font-size': 10 }, `${p}%`));
        });
        svg.appendChild(gridG);
        svg.appendChild(axisG);

        topChart.forEach((r, idx) => {
            const yTop = padTop + idx * rowH;
            const yMid = yTop + rowH / 2;
            const barW = Math.max(2, getX(r.share_pct) - padLeft);

            const hit = svgEl('rect', { x: 0, y: yTop, width: width, height: rowH, class: 'subchart-row-hit' });
            hit.addEventListener('mouseenter', () => {
                tooltip.innerHTML = `
                    <div class="tt-header"><span>${escapeHtml(r.store_label)}</span></div>
                    <div class="tt-row"><span class="tt-label">Ciudad</span><span class="tt-val">${escapeHtml(r.city)}</span></div>
                    <div class="tt-row"><span class="tt-label">Días más barato</span><span class="tt-val" style="color:#f59e0b">${r.days_best} / ${r.days_evaluated}</span></div>
                    <div class="tt-row"><span class="tt-label">Liderazgo</span><span class="tt-val">${r.share_pct.toFixed(1)}%</span></div>
                `;
                tooltip.style.display = 'block';
            });
            hit.addEventListener('mousemove', ev => {
                const boxRect = chartBox.getBoundingClientRect();
                const ttW = tooltip.offsetWidth || 210;
                let lx = ev.clientX - boxRect.left + 14;
                if (lx + ttW > boxRect.width - 8) lx = ev.clientX - boxRect.left - ttW - 14;
                tooltip.style.left = Math.max(8, lx) + 'px';
                tooltip.style.top = Math.max(8, ev.clientY - boxRect.top - 22) + 'px';
            });
            hit.addEventListener('mouseleave', () => { tooltip.style.display = 'none'; });
            svg.appendChild(hit);

            const fullLbl = STATE.storeScope === 'city' ? r.store_label : `${r.city} — ${r.store_label}`;
            const maxChars = width < 600 ? 24 : 38;
            const lbl = fullLbl.length > maxChars ? fullLbl.slice(0, maxChars - 1) + '…' : fullLbl;
            svg.appendChild(svgEl('text', {
                x: padLeft - 10, y: yMid + 4, 'text-anchor': 'end', fill: '#e2e8f0', 'font-size': 11,
                style: 'pointer-events:none;'
            }, lbl));

            svg.appendChild(svgEl('rect', {
                x: padLeft, y: yTop + 6, width: barW, height: rowH - 12, rx: 4, fill: '#f59e0b',
                opacity: 0.9, style: 'pointer-events:none;'
            }));
            svg.appendChild(svgEl('text', {
                x: width - 6, y: yMid + 4, 'text-anchor': 'end',
                fill: '#f8fafc', 'font-size': 11, 'font-weight': 700, style: 'pointer-events:none;'
            }, `${r.share_pct.toFixed(1)}% (${r.days_best}d)`));
        });

        // Sortable table
        const sk = STATE.storeSort.key;
        const sd = STATE.storeSort.dir;
        rankings.sort((a, b) => {
            const va = a[sk];
            const vb = b[sk];
            if (typeof va === 'string' || typeof vb === 'string') {
                return sd * String(va || '').localeCompare(String(vb || ''), 'es');
            }
            return sd * ((va ?? -Infinity) - (vb ?? -Infinity));
        });
        updateSortHeaders('tbl-stores', sk, sd);

        rankings.forEach(r => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td><strong>${escapeHtml(r.city)}</strong></td>
                <td>${escapeHtml(r.store_label)}</td>
                <td class="text-right font-mono">${r.days_best}</td>
                <td class="text-right font-mono">${r.days_evaluated}</td>
                <td class="text-right"><strong>${r.share_pct.toFixed(1)}%</strong></td>
            `;
            tbody.appendChild(tr);
        });
    }

    // -------------------------------------------------------------------------
    // Tab 4: History Table (synced with zoom window + sortable)
    // -------------------------------------------------------------------------

    function renderHistoryTable() {
        const tbody = document.querySelector('#tbl-history tbody');
        const infoEl = document.getElementById('history-range-info');
        tbody.innerHTML = '';

        const series = getVisibleSeries(STATE.basketKey, STATE.city);
        if (infoEl) {
            infoEl.textContent = series.length
                ? `Mostrando ${series.length} día(s) en la ventana activa (${series[0].date} → ${series[series.length - 1].date})`
                : 'Sin registros en la ventana seleccionada';
        }
        if (!series.length) {
            tbody.innerHTML = '<tr><td colspan="11" class="empty-state">No hay registros históricos en la ventana activa.</td></tr>';
            return;
        }

        const sk = STATE.historySort.key;
        const sd = STATE.historySort.dir;
        const rows = [...series].sort((a, b) => {
            const va = a[sk];
            const vb = b[sk];
            if (typeof va === 'string' || typeof vb === 'string') {
                return sd * String(va || '').localeCompare(String(vb || ''), 'es');
            }
            return sd * ((va ?? -Infinity) - (vb ?? -Infinity));
        });
        updateSortHeaders('tbl-history', sk, sd);

        rows.forEach(r => {
            const tr = document.createElement('tr');
            if (STATE.highlightedDate && r.date === STATE.highlightedDate) {
                tr.className = 'row-highlight';
            }
            const chgColor = r.change_prev_pct > 0 ? 'trend-up' : (r.change_prev_pct < 0 ? 'trend-down' : '');
            tr.innerHTML = `
                <td class="font-mono"><strong>${escapeHtml(r.date)}</strong></td>
                <td>${escapeHtml(STATE.city)}</td>
                <td class="text-right"><strong>${formatARS(r.ref)}</strong></td>
                <td class="text-right" style="color:var(--success);">${formatARS(r.min)}</td>
                <td class="text-right" style="color:var(--danger);">${formatARS(r.max)}</td>
                <td>${r.best_store_label ? escapeHtml(r.best_store_label) : '<span style="color:var(--text-muted)">N/D</span>'}</td>
                <td class="text-right">${formatARS(r.best_store_total)}</td>
                <td class="text-right ${chgColor}">${formatPct(r.change_prev_pct)}</td>
                <td class="text-right">${formatPct(r.dispersion_pct, false)}</td>
                <td class="text-center font-mono">${r.matched_items}/${r.requested_items}</td>
                <td class="text-right font-mono">${formatCarried(r)}</td>
            `;
            tbody.appendChild(tr);
        });
    }

    function formatCarried(r) {
        return r.prices === null || r.prices === undefined ? 'N/D' : `${r.carried_prices} de ${r.prices}`;
    }

    function updateSortHeaders(tableId, activeKey, dir) {
        document.querySelectorAll(`#${tableId} th.sortable`).forEach(th => {
            const key = th.getAttribute('data-sort');
            const isAct = key === activeKey;
            th.classList.toggle('sort-active', isAct);
            const ind = th.querySelector('.sort-ind');
            if (ind) ind.textContent = isAct ? (dir > 0 ? '▲' : '▼') : '⇅';
        });
    }

    // -------------------------------------------------------------------------
    // Export Helpers (CSV + SVG)
    // -------------------------------------------------------------------------

    function exportFilteredCSV() {
        const series = getVisibleSeries(STATE.basketKey, STATE.city);
        let csv = 'fecha,canasta,ciudad,precio_referencia,precio_minimo,precio_maximo,mejor_comercio,precio_mejor_comercio,dispersion_pct,articulos_cubiertos,articulos_solicitados,precios_usados,precios_arrastrados\n';
        series.forEach(r => {
            const storeEsc = String(r.best_store_label || '').replace(/"/g, '""');
            csv += `${r.date},"${STATE.basketKey}","${STATE.city}",${r.ref ?? ''},${r.min ?? ''},${r.max ?? ''},"${storeEsc}",${r.best_store_total ?? ''},${r.dispersion_pct ?? ''},${r.matched_items},${r.requested_items},${r.prices ?? ''},${r.carried_prices ?? ''}\n`;
        });
        const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `evolucion_${STATE.basketKey}_${STATE.city}_${formatIsoUTC(STATE.viewStartTs)}_${formatIsoUTC(STATE.viewEndTs)}.csv`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    }

    function exportChartSVG() {
        const orig = document.getElementById('svg-time-series');
        const clone = orig.cloneNode(true);
        clone.setAttribute('xmlns', SVG_NS);
        // Embed inline styling so the downloaded SVG renders cleanly standalone
        const styleEl = document.createElementNS(SVG_NS, 'style');
        styleEl.textContent = `
            svg { background: #0f172a; font-family: system-ui, -apple-system, sans-serif; }
            .chart-grid line { stroke: #26354c; stroke-dasharray: 3 3; stroke-width: 0.85; }
            .chart-grid-x line { stroke: #1e2d44; stroke-dasharray: 2 4; stroke-width: 0.8; }
            .chart-axis line { stroke: #475569; stroke-width: 1; }
            .chart-axis text { fill: #94a3b8; font-size: 11px; }
            .line-ref { fill: none; stroke: #38bdf8; stroke-width: 2.5; }
            .line-min { fill: none; stroke: #22c55e; stroke-width: 1.8; stroke-dasharray: 5 3; }
            .line-max { fill: none; stroke: #ef4444; stroke-width: 1.8; stroke-dasharray: 5 3; }
            .line-best-store { fill: none; stroke: #f59e0b; stroke-width: 2; }
            .line-city { fill: none; stroke-width: 2.3; }
            .area-spread { fill: rgba(56, 189, 248, 0.1); }
        `;
        clone.insertBefore(styleEl, clone.firstChild);
        const xml = new XMLSerializer().serializeToString(clone);
        const blob = new Blob([xml], { type: 'image/svg+xml;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `grafico_${STATE.basketKey}_${STATE.city}_${formatIsoUTC(STATE.viewStartTs)}_${formatIsoUTC(STATE.viewEndTs)}.svg`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    }

    // -------------------------------------------------------------------------
    // Global Event Wiring & Initialization
    // -------------------------------------------------------------------------

    function refreshAll() {
        syncDateInputsFromState();
        updateKPICards();
        renderSeriesControls();
        renderTimeSeriesChart();
        renderOverviewBrush();
        renderCityComparison();
        renderInflationDrivers();
        renderStoreRankings();
        renderHistoryTable();
    }

    function onBasketChanged() {
        STATE.basketKey = document.getElementById('sel-basket').value;
        STATE.compareCities = getDefaultCompareCities(STATE.basketKey, STATE.city);
        const bounds = getBasketDateBounds(STATE.basketKey, STATE.city);
        STATE.fullMinTs = bounds[0];
        STATE.fullMaxTs = bounds[1];
        STATE.viewStartTs = bounds[0];
        STATE.viewEndTs = bounds[1];
        STATE.activePreset = 'all';
        STATE.highlightedDate = null;
        refreshAll();
    }

    function onCityChanged() {
        STATE.city = document.getElementById('sel-city').value;
        STATE.compareCities.add(STATE.city);
        const bounds = getBasketDateBounds(STATE.basketKey, STATE.city);
        STATE.fullMinTs = bounds[0];
        STATE.fullMaxTs = bounds[1];
        const clamped = clampWindow(STATE.viewStartTs, STATE.viewEndTs, STATE.fullMinTs, STATE.fullMaxTs, DAY_MS);
        STATE.viewStartTs = clamped[0];
        STATE.viewEndTs = clamped[1];
        STATE.highlightedDate = null;
        refreshAll();
    }

    function onDateFilterChanged() {
        const s = parseIsoUTC(document.getElementById('dt-since').value);
        const e = parseIsoUTC(document.getElementById('dt-until').value);
        setViewWindow(
            Number.isFinite(s) ? s : STATE.fullMinTs,
            Number.isFinite(e) ? e : STATE.fullMaxTs,
            'custom'
        );
    }

    function resetDateFilter() {
        applyRangePreset('all');
    }

    function switchTab(tabId, btn) {
        document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
        document.querySelectorAll('.tab-btn').forEach(el => el.classList.remove('active'));
        document.getElementById(tabId).classList.add('active');
        if (btn) btn.classList.add('active');
        // Re-render newly visible SVG subcharts with real layout dimensions
        if (tabId === 'tab-cities') renderCityComparison();
        else if (tabId === 'tab-drivers') renderInflationDrivers();
        else if (tabId === 'tab-stores') renderStoreRankings();
        else if (tabId === 'tab-history') renderHistoryTable();
    }

    function wireSortTable(tableId, stateObj, renderFn) {
        document.querySelectorAll(`#${tableId} th.sortable`).forEach(th => {
            th.addEventListener('click', () => {
                const key = th.getAttribute('data-sort');
                if (stateObj.key === key) stateObj.dir *= -1;
                else {
                    stateObj.key = key;
                    stateObj.dir = key === 'product_name' || key === 'city' || key === 'store_label' ? 1 : -1;
                }
                renderFn();
            });
        });
    }

    function initApp() {
        const genEl = document.getElementById('lbl-generated-at');
        if (genEl && RAW_DATA.generated_at) {
            genEl.textContent = new Date(RAW_DATA.generated_at).toLocaleString('es-AR');
        }

        const selBasket = document.getElementById('sel-basket');
        selBasket.innerHTML = '';
        RAW_DATA.baskets.forEach(b => {
            const opt = document.createElement('option');
            opt.value = b.key;
            opt.textContent = `${b.name} (${b.items_count} ítems)`;
            selBasket.appendChild(opt);
        });

        const selCity = document.getElementById('sel-city');
        selCity.innerHTML = '';
        RAW_DATA.cities.forEach(c => {
            const opt = document.createElement('option');
            opt.value = c;
            opt.textContent = c;
            selCity.appendChild(opt);
        });

        STATE.basketKey = selBasket.value;
        STATE.city = selCity.value;
        STATE.compareCities = getDefaultCompareCities(STATE.basketKey, STATE.city);
        const bounds = getBasketDateBounds(STATE.basketKey, STATE.city);
        STATE.fullMinTs = bounds[0];
        STATE.fullMaxTs = bounds[1];
        STATE.viewStartTs = bounds[0];
        STATE.viewEndTs = bounds[1];

        // Toolbar button listeners
        document.querySelectorAll('[data-preset]').forEach(btn => {
            btn.addEventListener('click', () => applyRangePreset(btn.getAttribute('data-preset')));
        });
        document.querySelectorAll('[data-view]').forEach(btn => {
            btn.addEventListener('click', () => {
                STATE.chartView = btn.getAttribute('data-view');
                document.querySelectorAll('[data-view]').forEach(b => b.classList.toggle('active', b === btn));
                renderSeriesControls();
                renderTimeSeriesChart();
            });
        });
        document.querySelectorAll('[data-scale]').forEach(btn => {
            btn.addEventListener('click', () => {
                STATE.scaleMode = btn.getAttribute('data-scale');
                document.querySelectorAll('[data-scale]').forEach(b => b.classList.toggle('active', b === btn));
                renderTimeSeriesChart();
            });
        });
        document.querySelectorAll('[data-dragmode]').forEach(btn => {
            btn.addEventListener('click', () => {
                STATE.dragMode = btn.getAttribute('data-dragmode');
                document.querySelectorAll('[data-dragmode]').forEach(b => b.classList.toggle('active', b === btn));
                renderTimeSeriesChart();
            });
        });

        const btnZoomIn = document.getElementById('btn-zoom-in');
        const btnZoomOut = document.getElementById('btn-zoom-out');
        const btnZoomReset = document.getElementById('btn-zoom-reset');
        const btnExportSvg = document.getElementById('btn-export-svg');
        if (btnZoomIn) btnZoomIn.addEventListener('click', () => zoomByFactor(0.62));
        if (btnZoomOut) btnZoomOut.addEventListener('click', () => zoomByFactor(1.6));
        if (btnZoomReset) btnZoomReset.addEventListener('click', () => applyRangePreset('all'));
        if (btnExportSvg) btnExportSvg.addEventListener('click', exportChartSVG);

        // Sub-tab controls
        const selCitySort = document.getElementById('sel-city-sort');
        if (selCitySort) {
            selCitySort.addEventListener('change', () => {
                STATE.citySort = selCitySort.value;
                renderCityComparison();
            });
        }
        document.querySelectorAll('[data-driver-metric]').forEach(btn => {
            btn.addEventListener('click', () => {
                STATE.driverMetric = btn.getAttribute('data-driver-metric');
                document.querySelectorAll('[data-driver-metric]').forEach(b => b.classList.toggle('active', b === btn));
                renderInflationDrivers();
            });
        });
        const selDriverLimit = document.getElementById('sel-driver-limit');
        if (selDriverLimit) {
            selDriverLimit.addEventListener('change', () => {
                STATE.driverLimit = parseInt(selDriverLimit.value, 10) || 12;
                renderInflationDrivers();
            });
        }
        const inpDriverSearch = document.getElementById('inp-driver-search');
        if (inpDriverSearch) {
            inpDriverSearch.addEventListener('input', () => {
                STATE.driverSearch = inpDriverSearch.value;
                renderInflationDrivers();
            });
        }
        document.querySelectorAll('[data-store-scope]').forEach(btn => {
            btn.addEventListener('click', () => {
                STATE.storeScope = btn.getAttribute('data-store-scope');
                document.querySelectorAll('[data-store-scope]').forEach(b => b.classList.toggle('active', b === btn));
                renderStoreRankings();
            });
        });

        wireSortTable('tbl-drivers', STATE.driverSort, renderInflationDrivers);
        wireSortTable('tbl-stores', STATE.storeSort, renderStoreRankings);
        wireSortTable('tbl-history', STATE.historySort, renderHistoryTable);

        // Responsive redraw
        let resizeTimer = null;
        function scheduleRedraw() {
            clearTimeout(resizeTimer);
            resizeTimer = setTimeout(() => {
                renderTimeSeriesChart();
                renderOverviewBrush();
                const activeTab = document.querySelector('.tab-content.active');
                if (activeTab) {
                    if (activeTab.id === 'tab-cities') renderCityComparison();
                    else if (activeTab.id === 'tab-drivers') renderInflationDrivers();
                    else if (activeTab.id === 'tab-stores') renderStoreRankings();
                }
            }, 90);
        }
        if (typeof ResizeObserver !== 'undefined') {
            const ro = new ResizeObserver(scheduleRedraw);
            ro.observe(document.getElementById('time-series-container'));
        }
        window.addEventListener('resize', scheduleRedraw);

        refreshAll();
    }

    // Expose handlers invoked by HTML attributes
    root.onBasketChanged = onBasketChanged;
    root.onCityChanged = onCityChanged;
    root.onDateFilterChanged = onDateFilterChanged;
    root.resetDateFilter = resetDateFilter;
    root.switchTab = switchTab;
    root.exportFilteredCSV = exportFilteredCSV;
    root.SurEnPreciosChartHelpers = exportedHelpers;

    window.addEventListener('DOMContentLoaded', initApp);
})(typeof window !== 'undefined' ? window : globalThis);
