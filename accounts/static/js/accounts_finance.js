/* GlassEntials Accounts Portal — CSP-Safe Finance Interactive Script */
(function () {
    "use strict";

    function num(val, fallback) {
        var n = parseFloat(val);
        return Number.isFinite(n) ? n : (fallback || 0);
    }

    function parseLocaleNum(rawVal, localeCode, fallback) {
        var s = String(rawVal === undefined || rawVal === null ? "" : rawVal).trim();
        if (!s) return fallback || 0;
        s = s.replace(/[\s']/g, "");
        if (localeCode === "de-DE" || localeCode === "es-ES" || localeCode === "pt-BR" || localeCode === "fr-FR") {
            s = s.replace(/\./g, "").replace(",", ".");
        } else {
            s = s.replace(/,/g, "");
        }
        return num(s, fallback);
    }

    function getActiveNumberPrefs() {
        var cfg = getTaxConfig();
        var numFmt = String(cfg.number_format || "en-IN").trim() || "en-IN";
        var decMode = String(cfg.decimal_mode || "default").trim().toLowerCase();
        var decimals = (decMode === "0" || decMode === "1" || decMode === "2" || decMode === "3" || decMode === "4")
            ? parseInt(decMode, 10)
            : 2;
        return {
            numberFormat: numFmt,
            decimalMode: decMode,
            decimals: decimals,
            roundQuantity: !!cfg.round_quantity,
            roundRate: !!cfg.round_rate,
            customSymbol: String(cfg.custom_currency_symbol || "").trim().slice(0, 16),
        };
    }

    function formatLocaleNumber(val, localeCode, decCount) {
        var n = Math.abs(num(val, 0));
        var d = (typeof decCount === "number" && decCount >= 0 && decCount <= 4) ? decCount : 2;
        var fixed = n.toFixed(d);
        var parts = fixed.split(".");
        var intPart = parts[0] || "0";
        var decPart = parts[1] || "";
        var grouped = intPart;
        var decSep = ".";

        if (localeCode === "en-IN") {
            if (intPart.length > 3) {
                var last3 = intPart.slice(-3);
                var rest = intPart.slice(0, -3);
                grouped = rest.replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + last3;
            }
        } else if (localeCode === "de-DE" || localeCode === "es-ES" || localeCode === "pt-BR") {
            grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
            decSep = ",";
        } else if (localeCode === "fr-FR" || localeCode === "en-ZA") {
            grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
            decSep = localeCode === "fr-FR" ? "," : ".";
        } else if (localeCode === "de-CH") {
            grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, "'");
        } else {
            grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
        }
        return d > 0 && decPart ? (grouped + decSep + decPart) : grouped;
    }

    function getActiveCurrency() {
        var prefs = getActiveNumberPrefs();
        var sel = document.getElementById("qt-currency-select");
        if (sel && sel.options && sel.selectedIndex >= 0) {
            var opt = sel.options[sel.selectedIndex];
            if (opt && opt.value) {
                var baseSym = opt.getAttribute("data-symbol") || opt.value;
                return {
                    code: opt.value,
                    baseSymbol: baseSym,
                    symbol: prefs.customSymbol || baseSym,
                    name: opt.getAttribute("data-name") || opt.value,
                    major: opt.getAttribute("data-major") || opt.value,
                    minor: opt.getAttribute("data-minor") || "Cents",
                    locale: prefs.numberFormat || (opt.value === "INR" ? "en-IN" : "en-US"),
                };
            }
        }
        return {
            code: "INR",
            baseSymbol: "₹",
            symbol: prefs.customSymbol || "₹",
            name: "Indian Rupee",
            major: "Rupees",
            minor: "Paise",
            locale: prefs.numberFormat || "en-IN",
        };
    }

    function fmtMoney(val) {
        var cur = getActiveCurrency();
        var prefs = getActiveNumberPrefs();
        var n = num(val, 0);
        var neg = n < 0;
        var formatted = formatLocaleNumber(n, cur.locale, prefs.decimals);
        var sym = cur.symbol || "₹";
        var sep = sym.length > 1 && /^[A-Za-z.]+$/.test(sym) ? " " : "";
        return (neg ? "-" : "") + sym + sep + formatted;
    }

    /* ── Print Triggers ───────────────────────────────────────────────── */
    document.querySelectorAll("[data-print-trigger]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            window.print();
        });
    });

    function rupeesInWords(amount) {
        var cur = getActiveCurrency();
        var clamped = Math.round(Math.max(0, num(amount, 0)) * 100) / 100;
        var whole = Math.floor(clamped);
        var paise = Math.round((clamped - whole) * 100);
        if (paise >= 100) {
            whole += 1;
            paise -= 100;
        }
        if (whole === 0 && paise === 0) {
            return cur.code === "INR" ? "Zero Rupees Only" : ("Zero " + cur.major + " Only");
        }
        var ones = [
            "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
            "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
            "Seventeen", "Eighteen", "Nineteen"
        ];
        var tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];
        function twoDigits(n) {
            if (n < 20) return ones[n];
            return tens[Math.floor(n / 10)] + (n % 10 ? " " + ones[n % 10] : "");
        }
        function threeDigits(n) {
            var h = Math.floor(n / 100);
            var rem = n % 100;
            var parts = [];
            if (h) parts.push(ones[h] + " Hundred");
            if (rem) parts.push(twoDigits(rem));
            return parts.join(" ");
        }
        function convertWhole(n) {
            if (n === 0) return "Zero";
            var parts = [];
            var crore = Math.floor(n / 10000000);
            n %= 10000000;
            var lakh = Math.floor(n / 100000);
            n %= 100000;
            var thousand = Math.floor(n / 1000);
            n %= 1000;
            if (crore) parts.push(convertWhole(crore) + " Crore");
            if (lakh) parts.push(twoDigits(lakh) + " Lakh");
            if (thousand) parts.push(twoDigits(thousand) + " Thousand");
            if (n) parts.push(threeDigits(n));
            return parts.join(" ").trim();
        }
        function convertIntlWhole(n) {
            if (n === 0) return "Zero";
            var scales = ["", "Thousand", "Million", "Billion", "Trillion"];
            var parts = [];
            var idx = 0;
            while (n > 0 && idx < scales.length) {
                var chunk = n % 1000;
                if (chunk) {
                    var txt = threeDigits(chunk);
                    if (scales[idx]) txt += " " + scales[idx];
                    parts.unshift(txt);
                }
                n = Math.floor(n / 1000);
                idx += 1;
            }
            return parts.join(" ").trim();
        }
        if (cur.code === "INR") {
            var outInr = "Rupees " + convertWhole(whole);
            if (paise > 0) outInr += " and " + twoDigits(paise) + " Paise";
            return outInr + " Only";
        }
        var outIntl = whole > 0 ? (cur.major + " " + convertIntlWhole(whole)) : "";
        if (paise > 0) {
            var minorTxt = twoDigits(paise) + " " + cur.minor;
            outIntl = outIntl ? (outIntl + " and " + minorTxt) : minorTxt;
        }
        return outIntl + " Only";
    }

    /* ── Quotation / Invoice Line-Item Engine ─────────────────────────── */
    var docForm = document.getElementById("acc-fin-doc-form");
    var itemsTbody = document.getElementById("fin-items-tbody");
    var templateRow = document.getElementById("fin-item-row-template");
    var addRowBtn = document.getElementById("fin-btn-add-row");
    var cfgFormulaSel = document.getElementById("qt-cfg-formula");
    var qtDecimals = getActiveNumberPrefs().decimals;

    function syncGroupBannersToRows() {
        if (!itemsTbody) return;
        var hasBanners = !!itemsTbody.querySelector(".qt-ref-group-banner");
        if (!hasBanners) return;
        var curGroup = "";
        Array.from(itemsTbody.children).forEach(function (child) {
            if (child.classList.contains("qt-ref-group-banner")) {
                var bInp = child.querySelector(".qt-group-banner-input");
                curGroup = bInp ? bInp.value.trim() : "";
            } else if (child.classList.contains("fin-item-row")) {
                var gInp = child.querySelector(".qt-row-group-input");
                if (gInp) gInp.value = curGroup;
            }
        });
    }

    function renumberDocRows() {
        if (!itemsTbody) return;
        syncGroupBannersToRows();
        itemsTbody.querySelectorAll(".fin-item-row").forEach(function (row, idx) {
            var numEl = row.querySelector(".qt-row-num");
            if (numEl) {
                numEl.textContent = row.classList.contains("qt-ref-card")
                    ? String(idx + 1).padStart(2, "0")
                    : String(idx + 1);
            }
        });
    }

    function computeGlassAreaPerPiece(w, h, unit, uom, formula) {
        if (!(w > 0 && h > 0)) return 0;
        var areaSqFt = w * h;
        var normUom = (uom || "Inch").toLowerCase();
        if (normUom === "inch" || normUom === "inches") areaSqFt = (w * h) / 144.0;
        else if (normUom === "mm") areaSqFt = (w * h) / 92903.04;
        else if (normUom === "cm") areaSqFt = (w * h) / 929.0304;
        else if (normUom === "meter" || normUom === "mtr") areaSqFt = (w * h) * 10.7639104;

        var area = (unit === "Sq.M") ? (areaSqFt / 10.7639104) : areaSqFt;
        if (formula === "minimal_1") area = Math.max(1.0, area);
        else if (formula === "round_05") area = Math.ceil(area * 2.0) / 2.0;
        return area;
    }

    function getTaxConfig() {
        var inp = document.getElementById("qt-tax-config-input");
        if (!inp || !inp.value) {
            return { tax_type: "GST (India)", place_of_supply: "", cess_rate: 0, reverse_charge: false, is_configured: false };
        }
        try {
            var parsed = JSON.parse(inp.value);
            if (parsed && typeof parsed === "object") return parsed;
        } catch (_e) {}
        return { tax_type: "GST (India)", place_of_supply: "", cess_rate: 0, reverse_charge: false, is_configured: false };
    }

    function recalcDocRow(tr) {
        if (!tr) return { taxable: 0, gst: 0, gstRate: 18, total: 0 };
        var isRefCard = tr.classList.contains("qt-ref-card");
        var formulaEl = tr.querySelector(".fin-formula");
        var widthEl = tr.querySelector(".fin-width");
        var heightEl = tr.querySelector(".fin-height");
        var chAreaEl = tr.querySelector(".qt-ch-area");
        var uomEl = tr.querySelector(".qt-uom");
        var unitEl = tr.querySelector(".fin-unit") || tr.querySelector('select[name="unit[]"]');
        var qtyEl = tr.querySelector(".fin-qty");
        var cQtyEl = tr.querySelector(".fin-cqty");
        var cUnitDisp = tr.querySelector(".qt-cunit-disp");
        var rateEl = tr.querySelector(".fin-rate");
        var discEl = tr.querySelector(".fin-disc");
        var discTypeEl = tr.querySelector(".fin-disc-type");
        var gstEl = tr.querySelector(".fin-gst");

        var formula = (cfgFormulaSel && cfgFormulaSel.value) || (formulaEl ? formulaEl.value : "standard");
        if (formulaEl && cfgFormulaSel) formulaEl.value = formula;

        var w = num(widthEl && widthEl.value, 0);
        var h = num(heightEl && heightEl.value, 0);
        var numPrefs = getActiveNumberPrefs();
        qtDecimals = numPrefs.decimals;
        var qty = num(qtyEl && qtyEl.value, 1);
        if (numPrefs.roundQuantity) qty = Math.round(qty);
        var unitVal = unitEl ? unitEl.value : "Sq.Ft";
        var uomVal = uomEl ? uomEl.value : "Inch";
        var effQty = qty;
        var schemaMap = {};
        getActiveColumnsSchema().forEach(function (c) { schemaMap[c.key] = c; });

        if (isRefCard && chAreaEl) {
            if (schemaMap.carea && schemaMap.carea.type === "FORMULA" && schemaMap.carea.formula) {
                var customArea = evalCustomFormula(schemaMap.carea.formula, {
                    width: w, w: w, height: h, h: h, quantity: qty, qty: qty,
                    rate: num(rateEl && rateEl.value, 0)
                });
                chAreaEl.value = customArea.toFixed(qtDecimals);
            } else if (w > 0 && h > 0 && ["Sq.Ft", "Sq.M", "Sq.ft"].indexOf(unitVal) !== -1) {
                if (chAreaEl.dataset.manual !== "true") {
                    var perPieceArea = computeGlassAreaPerPiece(w, h, unitVal, uomVal, formula);
                    chAreaEl.value = perPieceArea.toFixed(qtDecimals);
                }
            } else if (w === 0 && h === 0 && chAreaEl.dataset.manual !== "true") {
                chAreaEl.value = "0";
            }

            var chAreaVal = num(chAreaEl.value, 0);
            if (schemaMap.cunit && schemaMap.cunit.type === "FORMULA" && schemaMap.cunit.formula) {
                effQty = evalCustomFormula(schemaMap.cunit.formula, {
                    width: w, w: w, height: h, h: h, chargeable_area: chAreaVal, carea: chAreaVal, quantity: qty, qty: qty
                });
                if (numPrefs.roundQuantity) effQty = Math.round(effQty);
                if (cQtyEl) cQtyEl.value = effQty.toFixed(qtDecimals);
            } else if (chAreaVal > 0) {
                effQty = chAreaVal * qty;
                if (numPrefs.roundQuantity) effQty = Math.round(effQty);
                if (cQtyEl) cQtyEl.value = effQty.toFixed(qtDecimals);
            } else {
                effQty = numPrefs.roundQuantity ? Math.round(qty) : qty;
                if (cQtyEl) cQtyEl.value = "";
            }
            if (cUnitDisp) cUnitDisp.textContent = formatLocaleNumber(effQty, numPrefs.numberFormat, qtDecimals);
        } else {
            var cQtyRaw = cQtyEl ? cQtyEl.value.trim() : "";
            if (formula === "area_sqft" && w > 0 && h > 0 && cQtyEl) {
                var area = ((w * h) / 144.0) * qty;
                cQtyEl.value = area.toFixed(qtDecimals);
                cQtyRaw = cQtyEl.value;
            }
            effQty = cQtyRaw !== "" ? num(cQtyRaw, qty) : qty;
            if (numPrefs.roundQuantity) effQty = Math.round(effQty);
        }

        var rateVal = num(rateEl && rateEl.value, 0);
        if (schemaMap.rate && schemaMap.rate.type === "FORMULA" && schemaMap.rate.formula) {
            rateVal = evalCustomFormula(schemaMap.rate.formula, {
                width: w, w: w, height: h, h: h, chargeable_area: chAreaVal || 0, carea: chAreaVal || 0,
                quantity: qty, qty: qty, charged_unit: effQty, chargeable_quantity: effQty, cunit: effQty
            });
            if (rateEl) rateEl.value = rateVal.toFixed(qtDecimals);
        }
        if (numPrefs.roundRate) rateVal = Math.round(rateVal);
        var base = effQty * rateVal;
        var disc = num(discEl && discEl.value, 0);
        var discType = discTypeEl ? discTypeEl.value : "flat";
        var discAmt = discType === "percent" ? (base * disc) / 100.0 : disc;
        var taxable = Math.max(base - discAmt, 0);
        var taxCfg = getTaxConfig();
        var isTaxNone = String(taxCfg.tax_type || "GST (India)").trim().toUpperCase() === "NONE";
        var rawGstVal = gstEl ? String(gstEl.value).trim() : "";
        var gstRate = isTaxNone ? 0 : (rawGstVal === "" ? 18 : num(rawGstVal, 18));
        if (schemaMap.amt && schemaMap.amt.type === "FORMULA" && schemaMap.amt.formula) {
            taxable = Math.max(0, evalCustomFormula(schemaMap.amt.formula, {
                width: w, w: w, height: h, h: h, chargeable_area: chAreaVal || 0, carea: chAreaVal || 0,
                quantity: qty, qty: qty, charged_unit: effQty, chargeable_quantity: effQty, cunit: effQty,
                rate: rateVal, discount: discAmt, gst_rate: gstRate, gst: gstRate
            }));
        }
        var gstAmt = (taxable * gstRate) / 100.0;
        var lineTotal = taxable + gstAmt;
        if (schemaMap.tot && schemaMap.tot.type === "FORMULA" && schemaMap.tot.formula) {
            lineTotal = Math.max(0, evalCustomFormula(schemaMap.tot.formula, {
                width: w, w: w, height: h, h: h, chargeable_area: chAreaVal || 0, carea: chAreaVal || 0,
                quantity: qty, qty: qty, charged_unit: effQty, chargeable_quantity: effQty, cunit: effQty,
                rate: rateVal, discount: discAmt, gst_rate: gstRate, gst: gstRate, amount: taxable, amt: taxable
            }));
        }

        var totalCell = tr.querySelector(".fin-row-total");
        if (totalCell) totalCell.textContent = fmtMoney(lineTotal);
        var amtDisp = tr.querySelector(".qt-amt-disp");
        if (amtDisp && document.activeElement !== amtDisp) {
            amtDisp.value = formatLocaleNumber(taxable, numPrefs.numberFormat, qtDecimals);
        }
        var totDisp = tr.querySelector(".qt-tot-disp");
        if (totDisp && document.activeElement !== totDisp) {
            totDisp.value = formatLocaleNumber(lineTotal, numPrefs.numberFormat, qtDecimals);
        }

        syncRowCustomValues(tr, {
            width: w,
            w: w,
            height: h,
            h: h,
            quantity: qty,
            qty: qty,
            chargeable_area: chAreaVal || 0,
            carea: chAreaVal || 0,
            charged_unit: effQty,
            chargeable_quantity: effQty,
            cunit: effQty,
            rate: rateVal,
            discount: disc,
            gst_rate: gstRate,
            gst: gstRate,
            amount: taxable,
            amt: taxable,
            total: lineTotal,
            tot: lineTotal,
        }, qtDecimals);
        return { taxable: taxable, gst: gstAmt, gstRate: gstRate, total: lineTotal };
    }

    function recalcDocTotals() {
        if (!itemsTbody) return;
        renumberDocRows();
        var subtotal = 0;
        var totalQtySum = 0;
        var buckets = {};
        itemsTbody.querySelectorAll(".fin-item-row").forEach(function (tr) {
            var res = recalcDocRow(tr);
            subtotal += res.taxable;
            buckets[res.gstRate] = (buckets[res.gstRate] || 0) + res.taxable;
            var qEl = tr.querySelector(".fin-qty");
            totalQtySum += Math.max(0, num(qEl && qEl.value, 0));
        });

        var totDiscEl = document.getElementById("fin-total-discount");
        var totDiscTypeEl = document.getElementById("fin-total-discount-type");
        var addChgEl = document.getElementById("fin-additional-charges");
        var taxChgListEl = document.getElementById("qt-chg-taxable-list");
        var chgListEl = document.getElementById("qt-chg-list");
        var chgRawEl = document.getElementById("qt-chg-raw-input");
        var chgTypeEl = document.getElementById("qt-chg-type-sel");
        var addChgTaxEl = document.getElementById("fin-additional-taxable");
        var addChgLblHidEl = document.getElementById("qt-chg-label-hidden");
        var isIgstEl = document.getElementById("fin-is-igst");

        var isIgst = !!(isIgstEl && isIgstEl.checked);
        var taxCfg = getTaxConfig();
        var taxType = String(taxCfg.tax_type || "GST (India)").trim() || "GST (India)";
        var taxIsNone = taxType.toUpperCase() === "NONE";
        var taxIsIndiaGst = taxType === "GST (India)";
        var cessRate = taxIsNone ? 0 : Math.max(0, num(taxCfg.cess_rate, 0));

        var rawDisc = num(totDiscEl && totDiscEl.value, 0);
        var discType = totDiscTypeEl ? totDiscTypeEl.value : "flat";
        var discAmt = discType === "percent" ? (subtotal * rawDisc) / 100.0 : rawDisc;
        var taxableBase = Math.max(subtotal - discAmt, 0);

        // Multi Additional Charges (With Tax service rows above Amount + Without Tax rows below GST)
        var chargesTaxable = 0;
        var chargesTaxableLegacy = 0;
        var serviceTaxBuckets = {};
        var chargesNonTax = 0;
        var charges = 0;
        var serializedCharges = [];
        var hasMultiChgUI = !!(taxChgListEl || chgListEl);
        if (hasMultiChgUI) {
            var chgRows = [];
            if (taxChgListEl) {
                taxChgListEl.querySelectorAll(".qt-chg-row").forEach(function (r) { chgRows.push(r); });
            }
            if (chgListEl) {
                chgListEl.querySelectorAll(".qt-chg-row").forEach(function (r) { chgRows.push(r); });
            }
            chgRows.forEach(function (rowEl) {
                var lblInp = rowEl.querySelector(".qt-chg-row-label");
                var valInp = rowEl.querySelector(".qt-chg-row-val");
                var typSel = rowEl.querySelector(".qt-chg-row-type");
                var taxHid = rowEl.querySelector(".qt-chg-row-taxable");
                var svcIdInp = rowEl.querySelector(".qt-chg-row-svc-id");
                var sacInp = rowEl.querySelector(".qt-chg-row-sac");
                var gstInp = rowEl.querySelector(".qt-chg-row-gst-rate");
                var taxLblSpan = rowEl.querySelector(".qt-chg-row-tax-lbl");
                var dispSpan = rowEl.querySelector(".qt-chg-row-disp");
                var amtBtn = rowEl.querySelector(".qt-taxchg-amt-btn");
                var gstLblEl = rowEl.querySelector(".qt-taxchg-gst-lbl");
                var gstDispEl = rowEl.querySelector(".qt-taxchg-gst-disp");

                var lbl = String(lblInp && lblInp.value ? lblInp.value : "Extra Charges").trim() || "Extra Charges";
                var rawChg = Math.max(0, num(valInp && valInp.value, 0));
                var chgType = typSel ? typSel.value : "flat";
                var isRowTax = !!(taxHid && taxHid.value === "1");
                var rawSvcId = svcIdInp && svcIdInp.value ? String(svcIdInp.value).trim() : "";
                var sacCode = sacInp && sacInp.value ? String(sacInp.value).trim() : "";
                var rawGstStr = gstInp && gstInp.value !== undefined ? String(gstInp.value).trim() : "";
                var hasExplicitGst = isRowTax && rawGstStr !== "";
                var rowGstRate = hasExplicitGst ? (taxIsNone ? 0 : Math.max(0, num(rawGstStr, 0))) : null;
                var rowAmt = chgType === "percent" ? (subtotal * rawChg) / 100.0 : rawChg;
                var rowAmtRounded = Number(rowAmt.toFixed(2));
                var rowGstAmt = rowGstRate !== null ? Number(((rowAmtRounded * rowGstRate) / 100.0).toFixed(2)) : 0;

                if (taxLblSpan) taxLblSpan.textContent = isRowTax ? "With Tax" : "Without Tax";
                if (dispSpan) dispSpan.textContent = fmtMoney(rowAmtRounded);
                if (amtBtn) amtBtn.textContent = fmtMoney(rowAmtRounded);
                if (gstLblEl) {
                    var rateTxt = rowGstRate !== null ? ("GST " + (Number.isInteger(rowGstRate) ? rowGstRate : rowGstRate.toFixed(2)) + "%") : "Taxable";
                    gstLblEl.textContent = sacCode ? (rateTxt + " · SAC " + sacCode) : rateTxt;
                }
                if (gstDispEl) {
                    gstDispEl.textContent = rowGstRate !== null ? fmtMoney(rowGstAmt) : "";
                }

                // Skip empty unchosen service placeholder rows in persisted totals/JSON
                if (rowEl.classList.contains("qt-taxchg-row") && !rawSvcId && rawChg === 0 && lbl === "Service Name") {
                    return;
                }

                if (isRowTax) {
                    chargesTaxable += rowAmtRounded;
                    if (rowGstRate !== null) {
                        var rKey = String(rowGstRate);
                        serviceTaxBuckets[rKey] = (serviceTaxBuckets[rKey] || 0) + rowAmtRounded;
                    } else {
                        chargesTaxableLegacy += rowAmtRounded;
                    }
                } else {
                    chargesNonTax += rowAmtRounded;
                }
                charges += rowAmtRounded;
                var chObj = {
                    label: lbl,
                    value: rawChg,
                    unit_type: chgType,
                    amount: rowAmtRounded,
                    taxable: isRowTax,
                };
                if (rawSvcId && /^\d+$/.test(rawSvcId)) chObj.service_id = Number(rawSvcId);
                if (sacCode) chObj.sac_code = sacCode;
                if (rowGstRate !== null) {
                    chObj.gst_rate = rowGstRate;
                    chObj.gst_amount = rowGstAmt;
                }
                serializedCharges.push(chObj);
            });
            if (addChgEl) addChgEl.value = charges.toFixed(2);
            if (addChgTaxEl) addChgTaxEl.checked = chargesTaxable > 0 && chargesNonTax === 0;
            if (addChgLblHidEl) {
                addChgLblHidEl.value = serializedCharges.map(function (x) { return x.label; }).join(", ");
            }
            var curCfgChg = getTaxConfig();
            if (serializedCharges.length > 0 || (curCfgChg.additional_charges_items && curCfgChg.additional_charges_items.length > 0)) {
                saveStudioConfig(function (c) {
                    c.additional_charges_items = serializedCharges;
                });
            }
        } else if (chgRawEl && addChgEl) {
            var rawChgLegacy = Math.max(0, num(chgRawEl.value, 0));
            var chgTypeLegacy = chgTypeEl ? chgTypeEl.value : "flat";
            charges = chgTypeLegacy === "percent" ? (subtotal * rawChgLegacy) / 100.0 : rawChgLegacy;
            addChgEl.value = charges.toFixed(2);
            if (addChgTaxEl && addChgTaxEl.checked) {
                chargesTaxable = charges;
                chargesTaxableLegacy = charges;
            } else {
                chargesNonTax = charges;
            }
        } else {
            charges = num(addChgEl && addChgEl.value, 0);
            if (addChgTaxEl && addChgTaxEl.checked) {
                chargesTaxable = charges;
                chargesTaxableLegacy = charges;
            } else {
                chargesNonTax = charges;
            }
        }

        var sgst = 0;
        var cgst = 0;
        var igst = 0;
        var slabEntries = [];
        if (!taxIsNone) {
            var mergedBuckets = {};
            var scale = subtotal > 0 ? taxableBase / subtotal : 1.0;
            Object.keys(buckets).forEach(function (rateKey) {
                var rate = num(rateKey, 18);
                var taxable = buckets[rateKey];
                var scaled = taxable * scale;
                if (chargesTaxableLegacy > 0 && subtotal > 0) {
                    scaled += chargesTaxableLegacy * (taxable / subtotal);
                }
                if (scaled > 0) {
                    mergedBuckets[String(rate)] = (mergedBuckets[String(rate)] || 0) + scaled;
                }
            });
            if (chargesTaxableLegacy > 0 && subtotal <= 0) {
                mergedBuckets["18"] = (mergedBuckets["18"] || 0) + chargesTaxableLegacy;
            }
            Object.keys(serviceTaxBuckets).forEach(function (sKey) {
                var sAmt = serviceTaxBuckets[sKey];
                if (sAmt > 0) {
                    mergedBuckets[sKey] = (mergedBuckets[sKey] || 0) + sAmt;
                }
            });
            Object.keys(mergedBuckets).sort(function (a, b) { return num(a, 0) - num(b, 0); }).forEach(function (rateKey) {
                var rate = num(rateKey, 18);
                var scaled = mergedBuckets[rateKey];
                if (scaled <= 0) return;
                if (isIgst) {
                    var iAmt = (scaled * rate) / 100.0;
                    igst += iAmt;
                    slabEntries.push({ rate: rate, taxable: scaled, igst: iAmt, cgst: 0, sgst: 0 });
                } else {
                    var sAmt = (scaled * (rate / 2.0)) / 100.0;
                    var cAmt = (scaled * (rate / 2.0)) / 100.0;
                    sgst += sAmt;
                    cgst += cAmt;
                    slabEntries.push({ rate: rate, taxable: scaled, igst: 0, cgst: cAmt, sgst: sAmt });
                }
            });
        }

        var gstTotal = taxIsNone ? 0 : (sgst + cgst + igst);
        var cessBase = taxableBase + chargesTaxable;
        var cessAmt = (cessBase * cessRate) / 100.0;
        var grandTotal = taxableBase + gstTotal + cessAmt + chargesTaxable + chargesNonTax;

        var elSub = document.getElementById("fin-disp-subtotal");
        var elCgst = document.getElementById("fin-disp-cgst");
        var elSgst = document.getElementById("fin-disp-sgst");
        var elIgst = document.getElementById("fin-disp-igst");
        var elGstTotal = document.getElementById("qt-disp-gst-total");
        var elTaxLbl = document.getElementById("qt-sum-tax-label");
        var elGrand = document.getElementById("fin-disp-grand-total");

        if (elSub) elSub.textContent = fmtMoney(subtotal + chargesTaxable);
        if (elCgst) elCgst.textContent = fmtMoney(cgst);
        if (elSgst) elSgst.textContent = fmtMoney(sgst);
        if (elIgst) elIgst.textContent = fmtMoney(igst);
        if (elGstTotal) elGstTotal.textContent = fmtMoney(gstTotal);
        if (elTaxLbl) elTaxLbl.textContent = taxIsNone ? "Tax (None)" : (taxIsIndiaGst ? "GST" : taxType);
        if (elGrand) elGrand.textContent = fmtMoney(grandTotal);

        var elDiscDisp = document.getElementById("qt-disp-discount");
        var elChgDisp = document.getElementById("qt-disp-charges");
        var elStickyTot = document.getElementById("qt-sticky-total");
        var elWords = document.getElementById("qt-words-text");
        var elRowCgst = document.getElementById("qt-row-cgst");
        var elRowSgst = document.getElementById("qt-row-sgst");
        var elRowIgst = document.getElementById("qt-row-igst");
        var elRowCess = document.getElementById("qt-row-cess");
        var elCessRate = document.getElementById("qt-disp-cess-rate");
        var elCessAmt = document.getElementById("qt-disp-cess");
        var elRcmWrap = document.getElementById("qt-sum-rcm-wrap");
        var elSlabs = document.getElementById("qt-tax-slabs");
        var elSupplyChip = document.getElementById("qt-tax-supply-chip");
        var elTotalQty = document.getElementById("qt-disp-total-qty");

        if (elDiscDisp) elDiscDisp.textContent = "- " + fmtMoney(discAmt);
        if (elChgDisp) elChgDisp.textContent = fmtMoney(charges);
        if (elStickyTot) elStickyTot.textContent = fmtMoney(grandTotal);
        if (elWords) elWords.textContent = rupeesInWords(grandTotal);
        if (elRowCgst) elRowCgst.style.display = (!taxIsNone && taxIsIndiaGst && !isIgst) ? "flex" : "none";
        if (elRowSgst) elRowSgst.style.display = (!taxIsNone && taxIsIndiaGst && !isIgst) ? "flex" : "none";
        if (elRowIgst) elRowIgst.style.display = (!taxIsNone && taxIsIndiaGst && isIgst) ? "flex" : "none";
        if (elRowCess) elRowCess.style.display = (!taxIsNone && cessRate > 0) ? "flex" : "none";
        if (elCessRate) elCessRate.textContent = Number.isInteger(cessRate) ? String(cessRate) : cessRate.toFixed(2);
        if (elCessAmt) elCessAmt.textContent = fmtMoney(cessAmt);
        if (elRcmWrap) elRcmWrap.style.display = taxCfg.reverse_charge ? "block" : "none";
        if (elSupplyChip) {
            elSupplyChip.textContent = taxIsNone
                ? "Tax Disabled (NONE)"
                : (!taxIsIndiaGst ? taxType : (isIgst ? "IGST (Inter-state)" : "CGST + SGST (Intra-state)"));
        }
        if (elTotalQty) elTotalQty.textContent = Number.isInteger(totalQtySum) ? String(totalQtySum) : totalQtySum.toFixed(2);

        if (elSlabs) {
            elSlabs.innerHTML = "";
            if (taxIsNone || !taxIsIndiaGst || !slabEntries.length) {
                elSlabs.style.display = "none";
            } else {
                elSlabs.style.display = "block";
                slabEntries.forEach(function (sl) {
                    var rowDiv = document.createElement("div");
                    rowDiv.className = "qt-slab-row";
                    var lbl = document.createElement("span");
                    lbl.textContent = sl.rate + "% GST on " + fmtMoney(sl.taxable);
                    var val = document.createElement("span");
                    val.textContent = isIgst
                        ? ("IGST " + fmtMoney(sl.igst))
                        : ("CGST " + fmtMoney(sl.cgst) + " + SGST " + fmtMoney(sl.sgst));
                    rowDiv.appendChild(lbl);
                    rowDiv.appendChild(val);
                    elSlabs.appendChild(rowDiv);
                });
            }
        }

        var advEl = document.getElementById("advance_payment");
        var balHiddenEl = document.getElementById("balance_payment");
        var balDispEl = document.getElementById("qt-disp-balance");
        var advVal = Math.max(0, num(advEl && advEl.value, 0));
        var balVal = Math.max(grandTotal - advVal, 0);
        if (balHiddenEl) balHiddenEl.value = balVal.toFixed(2);
        if (balDispEl) balDispEl.textContent = fmtMoney(balVal);
    }

    var DEFAULT_GOODS_COLUMNS = [
        { key: "desc", label: "Description of Goods", type: "TEXT", visible: true, private: false, is_custom: false, formula: "", pinned: true },
        { key: "w", label: "Width", type: "NUMBER", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "h", label: "Height", type: "NUMBER", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "carea", label: "Chargeable Area", type: "FORMULA", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "qty", label: "Quantity", type: "NUMBER", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "gst", label: "GST Rate", type: "NUMBER", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "cunit", label: "Charged Unit", type: "FORMULA", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "unit", label: "Unit", type: "TEXT", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "uom", label: "Unit of Measure", type: "TEXT", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "hsn", label: "HSN/SAC", type: "TEXT", visible: false, private: false, is_custom: false, formula: "", pinned: false },
        { key: "disc", label: "Discount", type: "CURRENCY", visible: false, private: false, is_custom: false, formula: "", pinned: false },
        { key: "rate", label: "Rate", type: "CURRENCY", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "amt", label: "Amount", type: "FORMULA", visible: true, private: false, is_custom: false, formula: "", pinned: false },
        { key: "tot", label: "Total", type: "FORMULA", visible: true, private: false, is_custom: false, formula: "", pinned: false }
    ];

    function cloneDefaultCols() {
        return DEFAULT_GOODS_COLUMNS.map(function (c) {
            return Object.assign({}, c);
        });
    }

    function getActiveColumnsSchema() {
        var cfg = getTaxConfig();
        if (Array.isArray(cfg.columns_schema) && cfg.columns_schema.length) {
            return cfg.columns_schema.map(function (c) { return Object.assign({}, c); });
        }
        return cloneDefaultCols();
    }

    function evalCustomFormula(expr, varsMap) {
        var src = String(expr || "").trim();
        if (!src) return 0;
        var tokens = [];
        var i = 0;
        while (i < src.length) {
            var ch = src[i];
            if (/\s/.test(ch)) { i += 1; continue; }
            if ("+-*/%()".indexOf(ch) !== -1) {
                tokens.push({ t: "op", v: ch });
                i += 1;
                continue;
            }
            if (/[0-9.]/.test(ch)) {
                var numStr = "";
                while (i < src.length && /[0-9.]/.test(src[i])) { numStr += src[i]; i += 1; }
                tokens.push({ t: "num", v: parseFloat(numStr) || 0 });
                continue;
            }
            if (/[a-zA-Z_]/.test(ch)) {
                var id = "";
                while (i < src.length && /[a-zA-Z0-9_]/.test(src[i])) { id += src[i]; i += 1; }
                tokens.push({ t: "id", v: id.toLowerCase() });
                continue;
            }
            return 0;
        }
        var pos = 0;
        function parseExpr() {
            var left = parseTerm();
            while (pos < tokens.length && tokens[pos].t === "op" && (tokens[pos].v === "+" || tokens[pos].v === "-")) {
                var op = tokens[pos++].v;
                var right = parseTerm();
                left = op === "+" ? (left + right) : (left - right);
            }
            return left;
        }
        function parseTerm() {
            var left = parseUnary();
            while (pos < tokens.length && tokens[pos].t === "op" && (tokens[pos].v === "*" || tokens[pos].v === "/" || tokens[pos].v === "%")) {
                var op = tokens[pos++].v;
                var right = parseUnary();
                if (op === "*") left = left * right;
                else if (op === "/") left = right !== 0 ? (left / right) : 0;
                else left = right !== 0 ? (left % right) : 0;
            }
            return left;
        }
        function parseUnary() {
            if (pos < tokens.length && tokens[pos].t === "op" && (tokens[pos].v === "+" || tokens[pos].v === "-")) {
                var op = tokens[pos++].v;
                var val = parseUnary();
                return op === "-" ? -val : val;
            }
            return parsePrimary();
        }
        function parsePrimary() {
            if (pos >= tokens.length) return 0;
            var tok = tokens[pos];
            if (tok.t === "num") { pos += 1; return tok.v; }
            if (tok.t === "id") { pos += 1; return Object.prototype.hasOwnProperty.call(varsMap, tok.v) ? num(varsMap[tok.v], 0) : 0; }
            if (tok.t === "op" && tok.v === "(") {
                pos += 1;
                var inner = parseExpr();
                if (pos < tokens.length && tokens[pos].t === "op" && tokens[pos].v === ")") pos += 1;
                return inner;
            }
            return 0;
        }
        var out = parseExpr();
        return Number.isFinite(out) ? out : 0;
    }

    function syncRowCustomValues(tr, baseVars, decPlaces) {
        if (!tr) return;
        var hiddenInp = tr.querySelector(".qt-row-custom-vals");
        if (!hiddenInp) return;
        var schema = getActiveColumnsSchema();
        var dataMap = {};
        try {
            var existing = JSON.parse(hiddenInp.value || "{}");
            if (existing && typeof existing === "object") dataMap = existing;
        } catch (_e) {}

        var vars = Object.assign({}, baseVars || {});
        schema.forEach(function (col) {
            if (!col.is_custom) return;
            var cellInp = tr.querySelector('.qt-custom-cell-inp[data-qt-custom-key="' + col.key + '"]');
            if (cellInp && col.type !== "FORMULA") {
                dataMap[col.key] = cellInp.value;
            }
            if (col.type === "NUMBER" || col.type === "CURRENCY") {
                var nv = num(dataMap[col.key], 0);
                vars[col.key.toLowerCase()] = nv;
                var slug = String(col.label || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
                if (slug && !Object.prototype.hasOwnProperty.call(vars, slug)) vars[slug] = nv;
            }
        });
        schema.forEach(function (col) {
            if (!col.is_custom || col.type !== "FORMULA") return;
            var fv = evalCustomFormula(col.formula || "", vars);
            var formatted = fv.toFixed(typeof decPlaces === "number" ? decPlaces : 2);
            dataMap[col.key] = formatted;
            var cellInp = tr.querySelector('.qt-custom-cell-inp[data-qt-custom-key="' + col.key + '"]');
            if (cellInp) cellInp.value = formatted;
            vars[col.key.toLowerCase()] = fv;
            var slug = String(col.label || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
            if (slug && !Object.prototype.hasOwnProperty.call(vars, slug)) vars[slug] = fv;
        });
        hiddenInp.value = JSON.stringify(dataMap);
    }

    function syncRowCustomCellsForContainer(fieldsBox, customDataMap, schema) {
        if (!fieldsBox) return;
        var schemaByKey = {};
        var customKeys = {};
        schema.forEach(function (col) {
            schemaByKey[col.key] = col;
            if (col.is_custom) customKeys[col.key] = col;
        });
        Array.from(fieldsBox.querySelectorAll(".qt-col-custom")).forEach(function (el) {
            var k = el.getAttribute("data-qt-col-key");
            if (!customKeys[k]) el.remove();
        });
        // Built-in columns removed from schema are hidden cleanly on the board
        Array.from(fieldsBox.children).forEach(function (el) {
            var bk = el.getAttribute("data-qt-col-key");
            if (bk && !schemaByKey[bk]) {
                el.classList.add("qt-col-hidden");
            }
        });
        schema.forEach(function (col) {
            var cell = fieldsBox.querySelector('[data-qt-col-key="' + col.key + '"]');
            if (!cell && col.is_custom) {
                cell = document.createElement("div");
                cell.className = "qt-col-custom";
                cell.setAttribute("data-qt-col-key", col.key);
                var inp = document.createElement("input");
                inp.className = "fin-input qt-custom-cell-inp";
                inp.setAttribute("data-qt-custom-key", col.key);
                inp.setAttribute("aria-label", col.label || col.key);
                if (col.type === "NUMBER" || col.type === "CURRENCY") {
                    inp.type = "number";
                    inp.step = "0.01";
                    inp.placeholder = "0";
                } else if (col.type === "DATE") {
                    inp.type = "date";
                } else if (col.type === "FORMULA") {
                    inp.type = "text";
                    inp.readOnly = true;
                    inp.value = "0.00";
                } else {
                    inp.type = "text";
                    inp.placeholder = col.label || "";
                }
                if (Object.prototype.hasOwnProperty.call(customDataMap, col.key)) {
                    inp.value = customDataMap[col.key];
                }
                if (fieldsBox.closest("#fin-items-tbody")) {
                    inp.addEventListener("input", recalcDocTotals);
                    inp.addEventListener("change", recalcDocTotals);
                }
                cell.appendChild(inp);
                fieldsBox.appendChild(cell);
            } else if (cell && col.is_custom) {
                var existingInp = cell.querySelector(".qt-custom-cell-inp");
                if (existingInp) {
                    if (col.type === "NUMBER" || col.type === "CURRENCY") {
                        existingInp.type = "number";
                        existingInp.step = "0.01";
                        existingInp.readOnly = false;
                    } else if (col.type === "DATE") {
                        existingInp.type = "date";
                        existingInp.readOnly = false;
                    } else if (col.type === "FORMULA") {
                        existingInp.type = "text";
                        existingInp.readOnly = true;
                    } else {
                        existingInp.type = "text";
                        existingInp.readOnly = false;
                    }
                    existingInp.setAttribute("aria-label", col.label || col.key);
                }
            } else if (cell && !col.is_custom && !col.pinned) {
                // Allow built-in non-select inputs (w, h, carea, qty, gst, hsn, disc, rate) to adapt to edited Column Type
                var bInp = cell.querySelector("input.fin-input:not(.qt-amt-disp):not(.qt-tot-disp)");
                if (bInp && bInp.type !== "hidden") {
                    if (col.type === "NUMBER" || col.type === "CURRENCY") {
                        bInp.type = "number";
                        bInp.step = "0.01";
                        bInp.readOnly = false;
                    } else if (col.type === "DATE") {
                        bInp.type = "date";
                        bInp.readOnly = false;
                    } else if (col.type === "FORMULA") {
                        bInp.type = "text";
                        bInp.readOnly = !!col.formula;
                    } else {
                        bInp.type = "text";
                        bInp.readOnly = false;
                    }
                }
            }
            if (cell) {
                cell.classList.toggle("qt-col-hidden", !col.visible);
                fieldsBox.appendChild(cell);
            }
        });
    }

    function applySavedColVisibilityToDoc() {
        var headerRow = document.getElementById("qt-ref-table-header");
        if (!headerRow) return;
        var schema = getActiveColumnsSchema();
        var schemaByKey = {};
        var customKeys = {};
        schema.forEach(function (c) {
            schemaByKey[c.key] = c;
            if (c.is_custom) customKeys[c.key] = c;
        });

        Array.from(headerRow.querySelectorAll(".qt-col-custom")).forEach(function (el) {
            var k = el.getAttribute("data-qt-col-key");
            if (!customKeys[k]) el.remove();
        });
        Array.from(headerRow.children).forEach(function (el) {
            var bk = el.getAttribute("data-qt-col-key");
            if (bk && !schemaByKey[bk]) {
                el.classList.add("qt-col-hidden");
            }
        });

        schema.forEach(function (col) {
            var hCell = headerRow.querySelector('[data-qt-col-key="' + col.key + '"]');
            if (!hCell && col.is_custom) {
                hCell = document.createElement("div");
                hCell.className = "qt-col-custom";
                hCell.setAttribute("data-qt-col-key", col.key);
                headerRow.appendChild(hCell);
            }
            if (hCell) {
                hCell.textContent = col.label || col.key;
                if (col.private && !col.pinned) {
                    var badge = document.createElement("span");
                    badge.className = "qt-hdr-priv-badge";
                    badge.textContent = "Private";
                    badge.title = "Hidden from client view and PDF";
                    hCell.appendChild(badge);
                }
                hCell.classList.toggle("qt-col-hidden", !col.visible);
                headerRow.appendChild(hCell);
            }
        });

        if (itemsTbody) {
            itemsTbody.querySelectorAll(".fin-item-row").forEach(function (row) {
                var fb = row.querySelector(".qt-ref-card-fields");
                var hid = row.querySelector(".qt-row-custom-vals");
                var map = {};
                if (hid) {
                    try { map = JSON.parse(hid.value || "{}") || {}; } catch (_e) { map = {}; }
                }
                syncRowCustomCellsForContainer(fb, map, schema);
            });
        }
        if (templateRow && templateRow.content) {
            var tmplFields = templateRow.content.querySelector(".qt-ref-card-fields");
            syncRowCustomCellsForContainer(tmplFields, {}, schema);
        }
    }

    function bindGroupBannerEvents(banner) {
        if (!banner) return;
        var inp = banner.querySelector(".qt-group-banner-input");
        var rm = banner.querySelector("[data-qt-rm-group]");
        if (inp) inp.addEventListener("input", syncGroupBannersToRows);
        if (rm) {
            rm.addEventListener("click", function () {
                banner.remove();
                syncGroupBannersToRows();
            });
        }
    }

    function reverseCalcRateFromRowAmount(tr, targetValue, fromTotalColumn) {
        var numPrefs = getActiveNumberPrefs();
        var dec = numPrefs.decimals;
        var qtyEl = tr.querySelector(".fin-qty");
        var cQtyEl = tr.querySelector(".fin-cqty");
        var chAreaEl = tr.querySelector(".qt-ch-area");
        var rateEl = tr.querySelector(".fin-rate");
        var discEl = tr.querySelector(".fin-disc");
        var discTypeEl = tr.querySelector(".fin-disc-type");
        var gstEl = tr.querySelector(".fin-gst");
        if (!rateEl) return;

        var qty = num(qtyEl && qtyEl.value, 1);
        if (numPrefs.roundQuantity) qty = Math.round(qty);
        var effQty = qty;
        var chAreaVal = chAreaEl ? num(chAreaEl.value, 0) : 0;
        var cQtyRaw = cQtyEl ? String(cQtyEl.value || "").trim() : "";
        if (chAreaEl && chAreaVal > 0) {
            effQty = chAreaVal * qty;
        } else if (cQtyRaw !== "") {
            effQty = num(cQtyRaw, qty);
        }
        if (numPrefs.roundQuantity) effQty = Math.round(effQty);

        var taxCfg = getTaxConfig();
        var isTaxNone = String(taxCfg.tax_type || "GST (India)").trim().toUpperCase() === "NONE";
        var rawGstVal = gstEl ? String(gstEl.value).trim() : "";
        var gstRate = isTaxNone ? 0 : (rawGstVal === "" ? 18 : num(rawGstVal, 18));

        var cleanTarget = Math.max(0, parseLocaleNum(targetValue, numPrefs.numberFormat, 0));
        var taxable = fromTotalColumn ? (cleanTarget / (1 + (gstRate / 100.0))) : cleanTarget;

        var disc = num(discEl && discEl.value, 0);
        var discType = discTypeEl ? discTypeEl.value : "flat";
        var baseTarget = taxable;
        if (discType === "percent") {
            baseTarget = disc < 100 ? (taxable / (1 - (disc / 100.0))) : taxable;
        } else {
            baseTarget = taxable + disc;
        }

        if (effQty > 0) {
            var computedRate = Math.max(0, baseTarget / effQty);
            if (numPrefs.roundRate) computedRate = Math.round(computedRate);
            var roundedDec = Number(computedRate.toFixed(dec));
            rateEl.value = (Math.abs((effQty * roundedDec) - baseTarget) < 0.005)
                ? roundedDec.toFixed(dec)
                : String(Number(computedRate.toFixed(4)));
        } else {
            rateEl.value = (0).toFixed(dec);
        }
    }

    function bindRowEvents(tr) {
        if (!tr) return;
        tr.querySelectorAll("input, select").forEach(function (inp) {
            if (inp.classList.contains("qt-amt-disp") || inp.classList.contains("qt-tot-disp")) {
                inp.addEventListener("focus", function () {
                    var np = getActiveNumberPrefs();
                    var plain = parseLocaleNum(inp.value, np.numberFormat, 0);
                    inp.value = plain === 0 ? "" : String(plain);
                });
                inp.addEventListener("input", function () {
                    reverseCalcRateFromRowAmount(tr, inp.value, inp.classList.contains("qt-tot-disp"));
                    recalcDocTotals();
                });
                inp.addEventListener("blur", function () {
                    reverseCalcRateFromRowAmount(tr, inp.value, inp.classList.contains("qt-tot-disp"));
                    recalcDocTotals();
                });
                return;
            }
            inp.addEventListener("input", function (ev) {
                if (ev.target.classList.contains("qt-ch-area")) {
                    ev.target.dataset.manual = "true";
                } else if (
                    ev.target.classList.contains("fin-width") ||
                    ev.target.classList.contains("fin-height") ||
                    ev.target.classList.contains("qt-uom") ||
                    ev.target.classList.contains("fin-unit")
                ) {
                    var ca = tr.querySelector(".qt-ch-area");
                    if (ca) delete ca.dataset.manual;
                }
                recalcDocTotals();
            });
            inp.addEventListener("change", recalcDocTotals);
        });
        var prodPicker = tr.querySelector(".fin-product-picker");
        if (prodPicker) {
            prodPicker.addEventListener("change", function () {
                var opt = prodPicker.options[prodPicker.selectedIndex];
                if (!opt || !opt.value) return;
                var nameInp = tr.querySelector('input[name="item_name[]"]');
                var descInp = tr.querySelector('input[name="description[]"]');
                var hsnInp = tr.querySelector('input[name="hsn_sac[]"]');
                var unitSel = tr.querySelector('select[name="unit[]"]');
                var rateInp = tr.querySelector('input[name="rate[]"]');
                var gstInp = tr.querySelector('input[name="gst_rate[]"]');
                if (nameInp && opt.dataset.name) nameInp.value = opt.dataset.name;
                if (descInp && opt.dataset.description) {
                    descInp.value = opt.dataset.description;
                    descInp.style.display = "block";
                    var exDr = tr.querySelector(".qt-ref-extra-drawer");
                    if (exDr) exDr.classList.add("is-open");
                }
                if (hsnInp && opt.dataset.hsn) hsnInp.value = opt.dataset.hsn;
                if (unitSel && opt.dataset.unit) unitSel.value = opt.dataset.unit;
                if (rateInp && opt.dataset.price) rateInp.value = opt.dataset.price;
                if (gstInp && opt.dataset.gst) gstInp.value = opt.dataset.gst;
                recalcDocTotals();
            });
        }
        var toggleDescBtn = tr.querySelector("[data-qt-toggle-desc]");
        if (toggleDescBtn) {
            toggleDescBtn.addEventListener("click", function () {
                var drawer = tr.querySelector(".qt-ref-extra-drawer");
                var descInp = tr.querySelector(".qt-item-desc-inp");
                if (drawer) drawer.classList.add("is-open");
                if (descInp) {
                    var visible = descInp.style.display !== "none";
                    descInp.style.display = visible && !descInp.value.trim() ? "none" : "block";
                    if (descInp.style.display !== "none") descInp.focus();
                }
            });
        }
        var imgInp = tr.querySelector(".qt-item-img-input");
        var imgThumb = tr.querySelector(".qt-ref-img-thumb");
        if (imgInp && imgThumb) {
            imgInp.addEventListener("change", function () {
                var f = imgInp.files && imgInp.files[0];
                if (f && f.type && f.type.indexOf("image/") === 0) {
                    imgThumb.src = URL.createObjectURL(f);
                    imgThumb.classList.remove("qt-col-hidden");
                    imgThumb.style.display = "inline-block";
                    var drawer = tr.querySelector(".qt-ref-extra-drawer");
                    if (drawer) drawer.classList.add("is-open");
                }
            });
        }
        var delBtn = tr.querySelector(".fin-remove-row");
        if (delBtn) {
            delBtn.addEventListener("click", function () {
                var rowsCount = itemsTbody.querySelectorAll(".fin-item-row").length;
                if (tr.classList.contains("qt-ref-card") || rowsCount > 1) {
                    tr.remove();
                    recalcDocTotals();
                } else {
                    tr.querySelectorAll("input").forEach(function (inp) {
                        if (inp.type === "hidden") {
                            if (inp.classList.contains("qt-row-custom-vals")) inp.value = "{}";
                            else if (!inp.classList.contains("fin-formula")) inp.value = "";
                        } else if (inp.classList.contains("fin-qty")) {
                            inp.value = "1";
                        } else if (inp.classList.contains("fin-gst")) {
                            inp.value = "18";
                        } else if (inp.type === "number") {
                            inp.value = "0";
                        } else {
                            inp.value = "";
                        }
                    });
                    tr.querySelectorAll("select").forEach(function (sel) {
                        if (sel.classList.contains("fin-product-picker")) sel.selectedIndex = 0;
                    });
                    recalcDocTotals();
                }
            });
        }
        var upBtn = tr.querySelector("[data-qt-move-up]");
        if (upBtn) {
            upBtn.addEventListener("click", function () {
                var prev = tr.previousElementSibling;
                if (prev) {
                    itemsTbody.insertBefore(tr, prev);
                    recalcDocTotals();
                }
            });
        }
        var downBtn = tr.querySelector("[data-qt-move-down]");
        if (downBtn) {
            downBtn.addEventListener("click", function () {
                var next = tr.nextElementSibling;
                if (next) {
                    itemsTbody.insertBefore(next, tr);
                    recalcDocTotals();
                }
            });
        }
        var dupBtn = tr.querySelector("[data-qt-dup-row]");
        if (dupBtn) {
            dupBtn.addEventListener("click", function () {
                var clone = tr.cloneNode(true);
                var srcSelects = tr.querySelectorAll("select");
                var dstSelects = clone.querySelectorAll("select");
                srcSelects.forEach(function (sel, idx) {
                    if (dstSelects[idx]) dstSelects[idx].value = sel.value;
                });
                var cloneFile = clone.querySelector(".qt-item-img-input");
                if (cloneFile) cloneFile.value = "";
                itemsTbody.insertBefore(clone, tr.nextSibling);
                bindRowEvents(clone);
                applySavedColVisibilityToDoc();
                recalcDocTotals();
            });
        }
    }

    if (itemsTbody) {
        itemsTbody.querySelectorAll(".qt-ref-group-banner").forEach(bindGroupBannerEvents);
        itemsTbody.querySelectorAll(".fin-item-row").forEach(bindRowEvents);
        applySavedColVisibilityToDoc();
        recalcDocTotals();
    }
    if (addRowBtn && templateRow && itemsTbody) {
        addRowBtn.addEventListener("click", function () {
            var clone = templateRow.content.firstElementChild.cloneNode(true);
            itemsTbody.appendChild(clone);
            bindRowEvents(clone);
            applySavedColVisibilityToDoc();
            recalcDocTotals();
            var nameInp = clone.querySelector('input[name="item_name[]"]');
            if (nameInp) nameInp.focus();
        });
    }
    var addGroupBtn = document.getElementById("qt-btn-add-group");
    if (addGroupBtn && templateRow && itemsTbody) {
        addGroupBtn.addEventListener("click", function () {
            var banner = document.createElement("div");
            banner.className = "qt-ref-group-banner";
            var badge = document.createElement("span");
            badge.className = "ws-badge ws-badge--info";
            badge.textContent = "Group";
            var grpInp = document.createElement("input");
            grpInp.type = "text";
            grpInp.className = "fin-input qt-group-banner-input";
            grpInp.placeholder = "Section / Group name (e.g. Toughened Glass)";
            var rmBtn = document.createElement("button");
            rmBtn.type = "button";
            rmBtn.className = "qt-icon-btn qt-icon-btn--danger";
            rmBtn.setAttribute("data-qt-rm-group", "");
            rmBtn.textContent = "×";
            banner.appendChild(badge);
            banner.appendChild(grpInp);
            banner.appendChild(rmBtn);
            itemsTbody.appendChild(banner);
            bindGroupBannerEvents(banner);

            var clone = templateRow.content.firstElementChild.cloneNode(true);
            itemsTbody.appendChild(clone);
            bindRowEvents(clone);
            applySavedColVisibilityToDoc();
            recalcDocTotals();
            grpInp.focus();
        });
    }

    var cfgAreaFormulaCfg = getTaxConfig().area_formula;
    if (cfgFormulaSel && cfgAreaFormulaCfg) {
        cfgFormulaSel.value = cfgAreaFormulaCfg;
    }

    if (cfgFormulaSel) {
        cfgFormulaSel.addEventListener("change", function () {
            if (itemsTbody) {
                itemsTbody.querySelectorAll(".qt-ch-area").forEach(function (ca) { delete ca.dataset.manual; });
            }
            saveStudioConfig(function (c) { c.area_formula = cfgFormulaSel.value || "standard"; });
            recalcDocTotals();
        });
    }

    // Customize Columns & Formulas Modal (#qt-cols-modal-backdrop)
    (function () {
        var colsBtn = document.getElementById("qt-btn-cfg-cols");
        var colsBackdrop = document.getElementById("qt-cols-modal-backdrop");
        var colsCloseBtn = document.getElementById("qt-cols-modal-close");
        var colsCancelBtn = document.getElementById("qt-cols-modal-cancel");
        var colsResetBtn = document.getElementById("qt-cols-modal-reset");
        var colsSaveBtn = document.getElementById("qt-cols-modal-save");
        var colsAddBtn = document.getElementById("qt-cols-add-btn");
        var colsList = document.getElementById("qt-cols-list");
        if (!colsBackdrop || !colsList) return;

        var draftCols = [];
        var dragSrcIdx = null;

        function renderColsModalList() {
            colsList.innerHTML = "";
            draftCols.forEach(function (col, idx) {
                var row = document.createElement("div");
                row.className = "qt-cols-row" + (col.pinned ? " is-pinned" : "") + (!col.visible ? " is-hidden-col" : "");
                if (!col.pinned) {
                    row.draggable = true;
                    row.addEventListener("dragstart", function (ev) {
                        dragSrcIdx = idx;
                        row.classList.add("is-dragging");
                        if (ev.dataTransfer) {
                            ev.dataTransfer.effectAllowed = "move";
                            ev.dataTransfer.setData("text/plain", String(idx));
                        }
                    });
                    row.addEventListener("dragend", function () {
                        row.classList.remove("is-dragging");
                        colsList.querySelectorAll(".qt-cols-row").forEach(function (r) { r.classList.remove("is-dragover"); });
                    });
                    row.addEventListener("dragover", function (ev) {
                        ev.preventDefault();
                        if (dragSrcIdx === null || dragSrcIdx === idx) return;
                        row.classList.add("is-dragover");
                    });
                    row.addEventListener("dragleave", function () {
                        row.classList.remove("is-dragover");
                    });
                    row.addEventListener("drop", function (ev) {
                        ev.preventDefault();
                        row.classList.remove("is-dragover");
                        if (dragSrcIdx === null || dragSrcIdx === idx || idx === 0) return;
                        var moved = draftCols.splice(dragSrcIdx, 1)[0];
                        draftCols.splice(idx, 0, moved);
                        dragSrcIdx = null;
                        renderColsModalList();
                    });
                }

                var mainRow = document.createElement("div");
                mainRow.className = "qt-cols-row-main";

                var dragHandle = document.createElement("span");
                dragHandle.className = "qt-cols-drag";
                dragHandle.title = col.pinned ? "Primary column" : "Drag to reorder";
                dragHandle.textContent = col.pinned ? "" : "⋮⋮";

                var nameInp = document.createElement("input");
                nameInp.type = "text";
                nameInp.className = "fin-input qt-compact-input";
                nameInp.value = col.label || "";
                nameInp.maxLength = 60;
                nameInp.placeholder = "Column Name";
                nameInp.addEventListener("input", function () {
                    col.label = nameInp.value;
                });

                var typeSel = document.createElement("select");
                typeSel.className = "fin-select qt-compact-input";
                ["TEXT", "NUMBER", "DATE", "CURRENCY", "FORMULA"].forEach(function (tOpt) {
                    var o = document.createElement("option");
                    o.value = tOpt;
                    o.textContent = tOpt;
                    if (String(col.type || "TEXT").toUpperCase() === tOpt) o.selected = true;
                    typeSel.appendChild(o);
                });
                typeSel.disabled = !!col.pinned;
                typeSel.addEventListener("change", function () {
                    col.type = typeSel.value;
                    if (col.type !== "FORMULA") col.formula = "";
                    renderColsModalList();
                });

                var actionsWrap = document.createElement("div");
                actionsWrap.className = "qt-cols-actions";

                if (!col.pinned) {
                    var visBtn = document.createElement("button");
                    visBtn.type = "button";
                    visBtn.className = "qt-cols-action-btn" + (col.visible ? "" : " is-off");
                    visBtn.title = col.visible ? "Hide column" : "Show column";
                    visBtn.innerHTML = col.visible ? "&#128065;" : "&#128683;";
                    visBtn.addEventListener("click", function () {
                        col.visible = !col.visible;
                        renderColsModalList();
                    });
                    actionsWrap.appendChild(visBtn);

                    var dupBtn = document.createElement("button");
                    dupBtn.type = "button";
                    dupBtn.className = "qt-cols-action-btn";
                    dupBtn.title = "Duplicate column";
                    dupBtn.innerHTML = "&#10697;";
                    dupBtn.addEventListener("click", function () {
                        var copyCol = Object.assign({}, col, {
                            key: "col_" + Date.now().toString(36) + "_" + Math.floor(Math.random() * 1000),
                            label: (col.label || "Column") + " Copy",
                            is_custom: true,
                            pinned: false,
                        });
                        draftCols.splice(idx + 1, 0, copyCol);
                        renderColsModalList();
                    });
                    actionsWrap.appendChild(dupBtn);

                    var delBtn = document.createElement("button");
                    delBtn.type = "button";
                    delBtn.className = "qt-cols-action-btn qt-cols-action-btn--danger";
                    delBtn.title = "Delete column";
                    delBtn.innerHTML = "&#128465;";
                    delBtn.addEventListener("click", function () {
                        draftCols.splice(idx, 1);
                        renderColsModalList();
                    });
                    actionsWrap.appendChild(delBtn);
                }

                mainRow.appendChild(dragHandle);
                mainRow.appendChild(nameInp);
                mainRow.appendChild(typeSel);
                mainRow.appendChild(actionsWrap);
                row.appendChild(mainRow);

                if (!col.pinned) {
                    var subOpts = document.createElement("div");
                    subOpts.className = "qt-cols-sub-opts";

                    var privLbl = document.createElement("label");
                    privLbl.className = "qt-cols-private-lbl";
                    var privChk = document.createElement("input");
                    privChk.type = "checkbox";
                    privChk.checked = !!col.private;
                    privChk.addEventListener("change", function () {
                        col.private = !!privChk.checked;
                    });
                    var privTxt = document.createElement("span");
                    privTxt.textContent = "Make private?";
                    var infoDot = document.createElement("span");
                    infoDot.className = "qt-cols-info-dot";
                    infoDot.textContent = "i";
                    infoDot.title = "Private columns are visible to your team in Create/Edit, and hidden from Client View & PDF.";
                    privLbl.appendChild(privChk);
                    privLbl.appendChild(privTxt);
                    privLbl.appendChild(infoDot);
                    subOpts.appendChild(privLbl);

                    var varTag = document.createElement("span");
                    varTag.className = "qt-cols-formula-hint";
                    varTag.textContent = "Token: " + col.key;
                    subOpts.appendChild(varTag);
                    row.appendChild(subOpts);

                    if (col.type === "FORMULA") {
                        var fWrap = document.createElement("div");
                        fWrap.className = "qt-cols-formula-row";
                        var defaultPh = {
                            carea: "Default: W × H by Area Formula (or type custom e.g. (width * height) / 144)",
                            cunit: "Default: chargeable_area * quantity (or type custom formula)",
                            amt: "Default: charged_unit * rate - discount (or type custom formula)",
                            tot: "Default: amount + gst (or type custom formula)"
                        }[col.key] || "Formula (e.g. width * height or quantity * rate)";
                        var fInp = document.createElement("input");
                        fInp.type = "text";
                        fInp.className = "fin-input qt-compact-input";
                        fInp.value = col.formula || "";
                        fInp.maxLength = 160;
                        fInp.placeholder = defaultPh;
                        fInp.addEventListener("input", function () {
                            col.formula = fInp.value;
                        });
                        var fHint = document.createElement("div");
                        fHint.className = "qt-cols-formula-hint";
                        fHint.textContent = "Variables: width, height, chargeable_area, quantity, charged_unit, rate, discount, gst_rate, amount, total";
                        fWrap.appendChild(fInp);
                        fWrap.appendChild(fHint);
                        row.appendChild(fWrap);
                    }
                }

                colsList.appendChild(row);
            });
        }

        function openColsModal() {
            draftCols = getActiveColumnsSchema();
            var cfg = getTaxConfig();
            if (cfgFormulaSel && cfg.area_formula) {
                cfgFormulaSel.value = cfg.area_formula;
            }
            renderColsModalList();
            colsBackdrop.classList.add("is-open");
        }

        function closeColsModal() {
            colsBackdrop.classList.remove("is-open");
        }

        if (colsBtn) colsBtn.addEventListener("click", openColsModal);
        if (colsCloseBtn) colsCloseBtn.addEventListener("click", closeColsModal);
        if (colsCancelBtn) colsCancelBtn.addEventListener("click", closeColsModal);
        colsBackdrop.addEventListener("click", function (ev) {
            if (ev.target === colsBackdrop) closeColsModal();
        });
        document.addEventListener("keydown", function (ev) {
            if (ev.key === "Escape" && colsBackdrop.classList.contains("is-open")) {
                closeColsModal();
            }
        });

        if (colsAddBtn) {
            colsAddBtn.addEventListener("click", function () {
                var customCount = draftCols.filter(function (c) { return c.is_custom; }).length + 1;
                var newKey = "col_" + Date.now().toString(36) + "_" + customCount;
                draftCols.push({
                    key: newKey,
                    label: "Column " + customCount,
                    type: "TEXT",
                    visible: true,
                    private: false,
                    is_custom: true,
                    formula: "",
                    pinned: false,
                });
                renderColsModalList();
                colsList.scrollTop = colsList.scrollHeight;
            });
        }

        if (colsResetBtn) {
            colsResetBtn.addEventListener("click", function () {
                draftCols = cloneDefaultCols();
                if (cfgFormulaSel) cfgFormulaSel.value = "standard";
                renderColsModalList();
            });
        }

        if (colsSaveBtn) {
            colsSaveBtn.addEventListener("click", function () {
                var cleaned = draftCols.map(function (c, i) {
                    var lbl = String(c.label || "").trim() || ("Column " + (i + 1));
                    return {
                        key: c.key,
                        label: lbl.slice(0, 60),
                        type: String(c.type || "TEXT").toUpperCase(),
                        visible: c.pinned ? true : !!c.visible,
                        private: c.pinned ? false : !!c.private,
                        is_custom: !!c.is_custom,
                        formula: c.type === "FORMULA" && !c.pinned ? String(c.formula || "").trim().slice(0, 160) : "",
                        pinned: !!c.pinned,
                    };
                });
                saveStudioConfig(function (c) {
                    c.columns_schema = cleaned;
                    c.area_formula = cfgFormulaSel ? (cfgFormulaSel.value || "standard") : "standard";
                });
                applySavedColVisibilityToDoc();
                recalcDocTotals();
                closeColsModal();
            });
        }
    })();

    if (docForm) {
        docForm.addEventListener("submit", function () {
            if (itemsTbody) recalcDocTotals();
        });
    }
    if (docForm) {
        ["fin-total-discount", "fin-total-discount-type", "fin-additional-charges", "qt-chg-raw-input", "qt-chg-type-sel", "fin-additional-taxable", "fin-is-igst", "advance_payment"].forEach(function (id) {
            var el = document.getElementById(id);
            if (el) {
                el.addEventListener("input", recalcDocTotals);
                el.addEventListener("change", recalcDocTotals);
            }
        });

        /* ── Interactive Summary Card Controls (Discounts / Additional Charges / GST / Total Qty) ── */
        var discEditor = document.getElementById("qt-disc-editor");
        var addDiscBtn = document.getElementById("qt-btn-add-disc");
        var rmDiscBtn = document.getElementById("qt-disc-rm");
        if (addDiscBtn && discEditor) {
            addDiscBtn.addEventListener("click", function () {
                discEditor.classList.add("is-open");
                var dInp = document.getElementById("fin-total-discount");
                if (dInp) {
                    dInp.focus();
                    if (typeof dInp.select === "function") dInp.select();
                }
            });
        }
        if (rmDiscBtn && discEditor) {
            rmDiscBtn.addEventListener("click", function () {
                var dInp = document.getElementById("fin-total-discount");
                var dTyp = document.getElementById("fin-total-discount-type");
                if (dInp) dInp.value = "0";
                if (dTyp) dTyp.value = "flat";
                discEditor.classList.remove("is-open");
                recalcDocTotals();
            });
        }

        var chgMenuWrap = document.getElementById("qt-chg-menu-wrap");
        var addChgBtn = document.getElementById("qt-btn-add-chg");
        var chgDropdown = document.getElementById("qt-chg-dropdown");
        var taxChgListBox = document.getElementById("qt-chg-taxable-list");
        var taxChgTemplate = document.getElementById("qt-chg-taxable-row-template");
        var chgListBox = document.getElementById("qt-chg-list");
        var chgTemplate = document.getElementById("qt-chg-row-template");

        var addChgModal = document.getElementById("qt-add-chg-modal-backdrop");
        var addChgModalTitle = document.getElementById("qt-add-chg-modal-title");
        var addChgErr = document.getElementById("qt-add-chg-error");
        var addChgEditId = document.getElementById("qt-add-chg-edit-id");
        var addChgNameInp = document.getElementById("qt-add-chg-name");
        var addChgNameCnt = document.getElementById("qt-add-chg-name-cnt");
        var addChgUnitSel = document.getElementById("qt-add-chg-unit");
        var addChgAmtInp = document.getElementById("qt-add-chg-amount");
        var addChgSacInp = document.getElementById("qt-add-chg-sac");
        var addChgGstInp = document.getElementById("qt-add-chg-gst");
        var addChgSaveBtn = document.getElementById("qt-add-chg-modal-save");
        var addChgDelBtn = document.getElementById("qt-add-chg-modal-delete");
        var addChgCancelBtn = document.getElementById("qt-add-chg-modal-cancel");
        var addChgCloseBtn = document.getElementById("qt-add-chg-modal-close");

        var savedAddChgServices = [];
        if (taxChgListBox) {
            try {
                savedAddChgServices = JSON.parse(taxChgListBox.getAttribute("data-services") || "[]") || [];
            } catch (_e) {
                savedAddChgServices = [];
            }
        }
        var activeTaxableRowTarget = null;

        function fmtGstShort(rateVal) {
            var n = num(rateVal, 0);
            return Number.isInteger(n) ? String(n) : n.toFixed(2);
        }

        function populateTaxableServiceSelect(selEl, selectedId) {
            if (!selEl) return;
            var curVal = selectedId !== undefined ? String(selectedId || "") : selEl.value;
            selEl.innerHTML = "";
            var ph = document.createElement("option");
            ph.value = "";
            ph.textContent = "Service Name";
            selEl.appendChild(ph);

            var newOp = document.createElement("option");
            newOp.value = "__new__";
            newOp.textContent = "+ Create New Service";
            selEl.appendChild(newOp);

            savedAddChgServices.forEach(function (svc) {
                var op = document.createElement("option");
                op.value = String(svc.id);
                op.textContent = svc.name + " (GST " + fmtGstShort(svc.gst_rate) + "%)";
                op.setAttribute("data-name", svc.name || "");
                op.setAttribute("data-amount", String(svc.default_amount || 0));
                op.setAttribute("data-unit", svc.unit_type || "flat");
                op.setAttribute("data-sac", svc.sac_hsn_code || "");
                op.setAttribute("data-gst", String(svc.gst_rate !== undefined ? svc.gst_rate : 18));
                if (curVal && curVal === String(svc.id)) op.selected = true;
                selEl.appendChild(op);
            });
        }

        function refreshAllTaxableSelects() {
            if (!taxChgListBox) return;
            taxChgListBox.querySelectorAll(".qt-taxchg-row").forEach(function (rowEl) {
                var sel = rowEl.querySelector(".qt-taxchg-select");
                var hid = rowEl.querySelector(".qt-chg-row-svc-id");
                populateTaxableServiceSelect(sel, hid ? hid.value : "");
            });
        }

        function applyServiceToTaxableRow(rowEl, svc, preserveCustomAmount) {
            if (!rowEl || !svc) return;
            var lblInp = rowEl.querySelector(".qt-chg-row-label");
            var svcIdInp = rowEl.querySelector(".qt-chg-row-svc-id");
            var sacInp = rowEl.querySelector(".qt-chg-row-sac");
            var gstInp = rowEl.querySelector(".qt-chg-row-gst-rate");
            var valInp = rowEl.querySelector(".qt-chg-row-val");
            var typSel = rowEl.querySelector(".qt-chg-row-type");
            var pickerWrap = rowEl.querySelector(".qt-taxchg-picker-wrap");
            var chosenWrap = rowEl.querySelector(".qt-taxchg-chosen");
            var nameBtn = rowEl.querySelector(".qt-taxchg-name-btn");
            var amtBtn = rowEl.querySelector(".qt-taxchg-amt-btn");
            var amtEdit = rowEl.querySelector(".qt-taxchg-amt-edit");
            var subLine = rowEl.querySelector(".qt-taxchg-sub");
            var selEl = rowEl.querySelector(".qt-taxchg-select");

            if (lblInp) lblInp.value = svc.name || "Service Name";
            if (svcIdInp) svcIdInp.value = svc.id ? String(svc.id) : "";
            if (sacInp) sacInp.value = svc.sac_hsn_code || "";
            if (gstInp) gstInp.value = String(svc.gst_rate !== undefined && svc.gst_rate !== null ? svc.gst_rate : 0);
            if (!preserveCustomAmount) {
                if (valInp) valInp.value = String(svc.default_amount || 0);
                if (typSel) typSel.value = svc.unit_type === "percent" ? "percent" : "flat";
            }
            if (nameBtn) nameBtn.textContent = svc.name || "Service Name";
            if (selEl && svc.id) selEl.value = String(svc.id);
            if (pickerWrap) pickerWrap.classList.add("qt-col-hidden");
            if (chosenWrap) chosenWrap.classList.remove("qt-col-hidden");
            if (amtBtn) amtBtn.classList.remove("qt-col-hidden");
            if (amtEdit) amtEdit.classList.add("qt-col-hidden");
            if (subLine) subLine.classList.remove("qt-col-hidden");
            recalcDocTotals();
        }

        function updateAddChgCounter() {
            if (!addChgNameCnt || !addChgNameInp) return;
            addChgNameCnt.textContent = String((addChgNameInp.value || "").length) + "/100";
        }

        function closeAddChgModal() {
            if (!addChgModal) return;
            addChgModal.classList.remove("is-open");
            activeTaxableRowTarget = null;
        }

        function openAddChgModal(svcData, targetRow) {
            if (!addChgModal) return;
            activeTaxableRowTarget = targetRow || null;
            if (addChgErr) {
                addChgErr.textContent = "";
                addChgErr.classList.add("qt-col-hidden");
            }
            var flatOpt = addChgUnitSel ? addChgUnitSel.querySelector('option[value="flat"]') : null;
            if (flatOpt) flatOpt.textContent = getActiveCurrency().symbol;

            var isEdit = !!(svcData && svcData.id);
            if (addChgModalTitle) addChgModalTitle.textContent = isEdit ? "Edit Additional Charge" : "Create New Additional Charge";
            if (addChgEditId) addChgEditId.value = isEdit ? String(svcData.id) : "";
            if (addChgNameInp) addChgNameInp.value = svcData ? (svcData.name || "") : "";
            if (addChgUnitSel) addChgUnitSel.value = (svcData && svcData.unit_type === "percent") ? "percent" : "flat";
            if (addChgAmtInp) addChgAmtInp.value = svcData && svcData.default_amount !== undefined ? String(svcData.default_amount) : "0";
            if (addChgSacInp) addChgSacInp.value = svcData ? (svcData.sac_hsn_code || "") : "";
            if (addChgGstInp) addChgGstInp.value = svcData && svcData.gst_rate !== undefined ? String(svcData.gst_rate) : "0";
            if (addChgDelBtn) {
                if (isEdit) addChgDelBtn.classList.remove("qt-col-hidden");
                else addChgDelBtn.classList.add("qt-col-hidden");
            }
            updateAddChgCounter();
            addChgModal.classList.add("is-open");
            if (addChgNameInp) {
                addChgNameInp.focus();
                if (typeof addChgNameInp.select === "function") addChgNameInp.select();
            }
        }

        function bindAdditionalChargeRow(rowEl) {
            if (!rowEl) return;
            var valInp = rowEl.querySelector(".qt-chg-row-val");
            var typSel = rowEl.querySelector(".qt-chg-row-type");
            var lblInp = rowEl.querySelector(".qt-chg-row-label");
            var taxHid = rowEl.querySelector(".qt-chg-row-taxable");
            var taxToggle = rowEl.querySelector(".qt-chg-row-tax-toggle");
            var rmBtn = rowEl.querySelector(".qt-chg-row-rm");

            [valInp, lblInp].forEach(function (el) {
                if (el) {
                    el.addEventListener("input", recalcDocTotals);
                    el.addEventListener("change", recalcDocTotals);
                }
            });
            if (typSel) typSel.addEventListener("change", recalcDocTotals);
            if (taxToggle && taxHid && !rowEl.classList.contains("qt-taxchg-row")) {
                taxToggle.addEventListener("click", function () {
                    taxHid.value = taxHid.value === "1" ? "0" : "1";
                    recalcDocTotals();
                });
            }
            if (rmBtn) {
                rmBtn.addEventListener("click", function () {
                    rowEl.remove();
                    recalcDocTotals();
                });
            }

            if (rowEl.classList.contains("qt-taxchg-row")) {
                var selEl = rowEl.querySelector(".qt-taxchg-select");
                var pickerWrap = rowEl.querySelector(".qt-taxchg-picker-wrap");
                var chosenWrap = rowEl.querySelector(".qt-taxchg-chosen");
                var nameBtn = rowEl.querySelector(".qt-taxchg-name-btn");
                var editSvcBtn = rowEl.querySelector(".qt-taxchg-edit-svc");
                var amtBtn = rowEl.querySelector(".qt-taxchg-amt-btn");
                var amtEdit = rowEl.querySelector(".qt-taxchg-amt-edit");
                var svcIdHid = rowEl.querySelector(".qt-chg-row-svc-id");
                var sacHid = rowEl.querySelector(".qt-chg-row-sac");
                var gstHid = rowEl.querySelector(".qt-chg-row-gst-rate");

                if (selEl) {
                    populateTaxableServiceSelect(selEl, svcIdHid ? svcIdHid.value : "");
                    selEl.addEventListener("change", function () {
                        var v = selEl.value;
                        if (v === "__new__") {
                            selEl.value = svcIdHid ? svcIdHid.value : "";
                            openAddChgModal(null, rowEl);
                            return;
                        }
                        if (!v) return;
                        var found = savedAddChgServices.find(function (s) { return String(s.id) === v; });
                        if (found) {
                            applyServiceToTaxableRow(rowEl, found, false);
                        }
                    });
                    selEl.addEventListener("blur", function () {
                        if (svcIdHid && svcIdHid.value && pickerWrap && chosenWrap) {
                            pickerWrap.classList.add("qt-col-hidden");
                            chosenWrap.classList.remove("qt-col-hidden");
                        }
                    });
                }
                if (nameBtn && pickerWrap && chosenWrap && selEl) {
                    nameBtn.addEventListener("click", function () {
                        chosenWrap.classList.add("qt-col-hidden");
                        pickerWrap.classList.remove("qt-col-hidden");
                        selEl.focus();
                    });
                }
                if (editSvcBtn) {
                    editSvcBtn.addEventListener("click", function () {
                        var sid = svcIdHid && svcIdHid.value ? Number(svcIdHid.value) : null;
                        var found = sid ? savedAddChgServices.find(function (s) { return s.id === sid; }) : null;
                        var payloadObj = found || {
                            id: sid || "",
                            name: lblInp ? lblInp.value : "",
                            default_amount: valInp ? num(valInp.value, 0) : 0,
                            unit_type: typSel ? typSel.value : "flat",
                            sac_hsn_code: sacHid ? sacHid.value : "",
                            gst_rate: gstHid ? num(gstHid.value, 18) : 18,
                        };
                        openAddChgModal(payloadObj, rowEl);
                    });
                }
                if (amtBtn && amtEdit && valInp) {
                    amtBtn.addEventListener("click", function () {
                        amtBtn.classList.add("qt-col-hidden");
                        amtEdit.classList.remove("qt-col-hidden");
                        valInp.focus();
                        if (typeof valInp.select === "function") valInp.select();
                    });
                    amtEdit.addEventListener("focusout", function () {
                        window.setTimeout(function () {
                            if (!amtEdit.contains(document.activeElement)) {
                                amtEdit.classList.add("qt-col-hidden");
                                amtBtn.classList.remove("qt-col-hidden");
                                recalcDocTotals();
                            }
                        }, 120);
                    });
                }
            }
        }

        if (taxChgListBox) {
            taxChgListBox.querySelectorAll(".qt-chg-row").forEach(bindAdditionalChargeRow);
        }
        if (chgListBox) {
            chgListBox.querySelectorAll(".qt-chg-row").forEach(bindAdditionalChargeRow);
        }

        if (addChgNameInp) {
            addChgNameInp.addEventListener("input", updateAddChgCounter);
        }
        if (addChgCancelBtn) addChgCancelBtn.addEventListener("click", closeAddChgModal);
        if (addChgCloseBtn) addChgCloseBtn.addEventListener("click", closeAddChgModal);
        if (addChgModal) {
            addChgModal.addEventListener("click", function (ev) {
                if (ev.target === addChgModal) closeAddChgModal();
            });
            document.addEventListener("keydown", function (ev) {
                if (ev.key === "Escape" && addChgModal.classList.contains("is-open")) {
                    closeAddChgModal();
                }
            });
        }
        if (addChgSaveBtn && addChgModal) {
            addChgSaveBtn.addEventListener("click", function () {
                var nm = (addChgNameInp && addChgNameInp.value ? addChgNameInp.value : "").trim();
                if (!nm) {
                    if (addChgErr) {
                        addChgErr.textContent = "Please enter an Item Name (e.g. Unloading, Freight).";
                        addChgErr.classList.remove("qt-col-hidden");
                    }
                    if (addChgNameInp) addChgNameInp.focus();
                    return;
                }
                if (addChgErr) addChgErr.classList.add("qt-col-hidden");
                var saveUrl = addChgModal.getAttribute("data-save-url");
                var csrfTok = addChgModal.getAttribute("data-csrf") || "";
                var body = {
                    id: addChgEditId && addChgEditId.value ? Number(addChgEditId.value) : null,
                    name: nm,
                    default_amount: num(addChgAmtInp && addChgAmtInp.value, 0),
                    unit_type: addChgUnitSel ? addChgUnitSel.value : "flat",
                    sac_hsn_code: (addChgSacInp && addChgSacInp.value ? addChgSacInp.value : "").trim(),
                    gst_rate: Math.min(100, Math.max(0, num(addChgGstInp && addChgGstInp.value, 0))),
                };
                addChgSaveBtn.disabled = true;
                fetch(saveUrl, {
                    method: "POST",
                    headers: { "Content-Type": "application/json", "X-CSRFToken": csrfTok },
                    body: JSON.stringify(body),
                })
                    .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
                    .then(function (res) {
                        addChgSaveBtn.disabled = false;
                        if (!res.ok || !res.data || !res.data.success) {
                            if (addChgErr) {
                                addChgErr.textContent = (res.data && res.data.error) || "Could not save additional charge service.";
                                addChgErr.classList.remove("qt-col-hidden");
                            }
                            return;
                        }
                        savedAddChgServices = res.data.services || [];
                        refreshAllTaxableSelects();
                        var svc = res.data.service;
                        if (svc && activeTaxableRowTarget) {
                            applyServiceToTaxableRow(activeTaxableRowTarget, svc, false);
                        }
                        // Also refresh any sibling rows linked to this same service ID
                        if (svc && taxChgListBox) {
                            taxChgListBox.querySelectorAll(".qt-taxchg-row").forEach(function (r) {
                                var hid = r.querySelector(".qt-chg-row-svc-id");
                                if (r !== activeTaxableRowTarget && hid && hid.value === String(svc.id)) {
                                    applyServiceToTaxableRow(r, svc, true);
                                }
                            });
                        }
                        closeAddChgModal();
                    })
                    .catch(function () {
                        addChgSaveBtn.disabled = false;
                        if (addChgErr) {
                            addChgErr.textContent = "Network error while saving service.";
                            addChgErr.classList.remove("qt-col-hidden");
                        }
                    });
            });
        }
        if (addChgDelBtn && addChgModal) {
            addChgDelBtn.addEventListener("click", function () {
                var sid = addChgEditId && addChgEditId.value ? Number(addChgEditId.value) : null;
                if (!sid) return;
                var tpl = addChgDelBtn.getAttribute("data-delete-url-tpl") || "/quotations/api/additional-charges/0/delete";
                var delUrl = tpl.replace("/0/", "/" + sid + "/");
                var csrfTok = addChgModal.getAttribute("data-csrf") || "";
                fetch(delUrl, {
                    method: "POST",
                    headers: { "Content-Type": "application/json", "X-CSRFToken": csrfTok },
                })
                    .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
                    .then(function (res) {
                        if (!res.ok || !res.data || !res.data.success) return;
                        savedAddChgServices = res.data.services || [];
                        refreshAllTaxableSelects();
                        if (activeTaxableRowTarget) {
                            activeTaxableRowTarget.remove();
                            recalcDocTotals();
                        }
                        closeAddChgModal();
                    });
            });
        }

        if (addChgBtn && chgDropdown) {
            addChgBtn.addEventListener("click", function (ev) {
                ev.stopPropagation();
                var nowOpen = !chgDropdown.classList.contains("is-open");
                chgDropdown.classList.toggle("is-open", nowOpen);
                addChgBtn.classList.toggle("is-open", nowOpen);
                addChgBtn.setAttribute("aria-expanded", nowOpen ? "true" : "false");
            });
            chgDropdown.querySelectorAll("[data-qt-add-chg-tax]").forEach(function (optBtn) {
                optBtn.addEventListener("click", function () {
                    var withTax = optBtn.getAttribute("data-qt-add-chg-tax") === "1";
                    chgDropdown.classList.remove("is-open");
                    addChgBtn.classList.remove("is-open");
                    addChgBtn.setAttribute("aria-expanded", "false");
                    if (withTax) {
                        if (taxChgListBox && taxChgTemplate && taxChgTemplate.content && taxChgTemplate.content.firstElementChild) {
                            var newTaxRow = taxChgTemplate.content.firstElementChild.cloneNode(true);
                            var flatOptT = newTaxRow.querySelector('.qt-chg-row-type option[value="flat"]');
                            if (flatOptT) flatOptT.textContent = getActiveCurrency().symbol;
                            taxChgListBox.appendChild(newTaxRow);
                            bindAdditionalChargeRow(newTaxRow);
                            recalcDocTotals();
                            if (savedAddChgServices.length === 0) {
                                openAddChgModal(null, newTaxRow);
                            } else {
                                var selT = newTaxRow.querySelector(".qt-taxchg-select");
                                if (selT) selT.focus();
                            }
                        }
                    } else if (chgListBox && chgTemplate && chgTemplate.content && chgTemplate.content.firstElementChild) {
                        var newRow = chgTemplate.content.firstElementChild.cloneNode(true);
                        var taxHid = newRow.querySelector(".qt-chg-row-taxable");
                        var flatOpt = newRow.querySelector('.qt-chg-row-type option[value="flat"]');
                        if (taxHid) taxHid.value = "0";
                        if (flatOpt) flatOpt.textContent = getActiveCurrency().symbol;
                        chgListBox.appendChild(newRow);
                        bindAdditionalChargeRow(newRow);
                        recalcDocTotals();
                        var valInp = newRow.querySelector(".qt-chg-row-val");
                        if (valInp) {
                            valInp.focus();
                            if (typeof valInp.select === "function") valInp.select();
                        }
                    }
                });
            });
            document.addEventListener("click", function (ev) {
                if (chgMenuWrap && !chgMenuWrap.contains(ev.target)) {
                    chgDropdown.classList.remove("is-open");
                    addChgBtn.classList.remove("is-open");
                    addChgBtn.setAttribute("aria-expanded", "false");
                }
            });
            document.addEventListener("keydown", function (ev) {
                if (ev.key === "Escape" && chgDropdown.classList.contains("is-open")) {
                    chgDropdown.classList.remove("is-open");
                    addChgBtn.classList.remove("is-open");
                    addChgBtn.setAttribute("aria-expanded", "false");
                }
            });
        }

        var gstEditBtn = document.getElementById("qt-sum-gst-edit");
        var cfgGstBtn = document.getElementById("qt-btn-cfg-gst");
        var taxBackdrop = document.getElementById("qt-tax-modal-backdrop");
        var taxCfgInput = document.getElementById("qt-tax-config-input");
        var taxPillGrid = document.getElementById("qt-tax-pill-grid");
        var taxAddCustomBtn = document.getElementById("qt-tax-add-custom-btn");
        var taxCustomBox = document.getElementById("qt-tax-custom-box");
        var taxCustomName = document.getElementById("qt-tax-custom-name");
        var taxCustomApply = document.getElementById("qt-tax-custom-apply");
        var taxPosSec = document.getElementById("qt-tax-pos-sec");
        var taxPosSel = document.getElementById("qt-tax-pos-select");
        var taxGstSec = document.getElementById("qt-tax-gst-sec");
        var modalIgstRadio = document.getElementById("qt-modal-gst-igst");
        var modalCgstRadio = document.getElementById("qt-modal-gst-cgst");
        var taxAddCessBtn = document.getElementById("qt-tax-add-cess-btn");
        var taxCessWrap = document.getElementById("qt-tax-cess-wrap");
        var taxCessInp = document.getElementById("qt-tax-cess-input");
        var taxCessRm = document.getElementById("qt-tax-cess-rm");
        var taxRcmChk = document.getElementById("qt-tax-rcm-chk");
        var taxSaveBtn = document.getElementById("qt-tax-modal-save");
        var taxCancelBtn = document.getElementById("qt-tax-modal-cancel");
        var taxCloseBtn = document.getElementById("qt-tax-modal-close");

        var draftTaxType = "GST (India)";

        function syncModalSectionVisibility(tType) {
            var upper = String(tType || "").trim().toUpperCase();
            var isNone = upper === "NONE";
            var isIndiaGst = String(tType || "").trim() === "GST (India)";
            if (taxPosSec) taxPosSec.classList.toggle("qt-tax-sec-disabled", isNone);
            if (taxGstSec) taxGstSec.classList.toggle("qt-tax-sec-disabled", isNone || !isIndiaGst);
            if (taxPosSel) taxPosSel.disabled = isNone;
            if (modalIgstRadio) modalIgstRadio.disabled = isNone || !isIndiaGst;
            if (modalCgstRadio) modalCgstRadio.disabled = isNone || !isIndiaGst;
        }

        function setModalActiveTaxPill(tType) {
            draftTaxType = String(tType || "GST (India)").trim() || "GST (India)";
            if (taxPillGrid) {
                var pills = taxPillGrid.querySelectorAll("[data-qt-tax-pill]");
                var matched = false;
                pills.forEach(function (p) {
                    var hit = p.getAttribute("data-qt-tax-pill") === draftTaxType;
                    p.classList.toggle("is-active", hit);
                    if (hit) matched = true;
                });
                if (!matched && taxAddCustomBtn) {
                    var customBtn = document.createElement("button");
                    customBtn.type = "button";
                    customBtn.className = "qt-tax-pill is-active";
                    customBtn.setAttribute("data-qt-tax-pill", draftTaxType);
                    customBtn.textContent = draftTaxType;
                    taxPillGrid.insertBefore(customBtn, taxAddCustomBtn);
                }
            }
            syncModalSectionVisibility(draftTaxType);
        }

        function openTaxModal() {
            if (!taxBackdrop) return;
            var cfg = getTaxConfig();
            setModalActiveTaxPill(cfg.tax_type || "GST (India)");
            if (taxCustomBox) taxCustomBox.classList.remove("is-open");
            if (taxPosSel && cfg.place_of_supply) {
                Array.from(taxPosSel.options).forEach(function (opt) {
                    if (opt.value.toLowerCase() === String(cfg.place_of_supply).toLowerCase()) {
                        taxPosSel.value = opt.value;
                    }
                });
            }
            var curIgst = !!(document.getElementById("fin-is-igst") && document.getElementById("fin-is-igst").checked);
            if (modalIgstRadio) modalIgstRadio.checked = curIgst;
            if (modalCgstRadio) modalCgstRadio.checked = !curIgst;

            var cRate = Math.max(0, num(cfg.cess_rate, 0));
            if (taxCessInp) taxCessInp.value = cRate > 0 ? String(cRate) : "0";
            if (taxCessWrap) taxCessWrap.classList.toggle("is-open", cRate > 0);
            if (taxRcmChk) taxRcmChk.checked = !!cfg.reverse_charge;

            taxBackdrop.classList.add("is-open");
        }

        function closeTaxModal() {
            if (taxBackdrop) taxBackdrop.classList.remove("is-open");
        }

        if (gstEditBtn) gstEditBtn.addEventListener("click", openTaxModal);
        if (cfgGstBtn) cfgGstBtn.addEventListener("click", openTaxModal);
        if (taxCloseBtn) taxCloseBtn.addEventListener("click", closeTaxModal);
        if (taxCancelBtn) taxCancelBtn.addEventListener("click", closeTaxModal);
        if (taxBackdrop) {
            taxBackdrop.addEventListener("click", function (ev) {
                if (ev.target === taxBackdrop) closeTaxModal();
            });
            document.addEventListener("keydown", function (ev) {
                if (ev.key === "Escape" && taxBackdrop.classList.contains("is-open")) {
                    closeTaxModal();
                }
            });
        }

        if (taxPillGrid) {
            taxPillGrid.addEventListener("click", function (ev) {
                var pill = ev.target.closest("[data-qt-tax-pill]");
                if (!pill) return;
                setModalActiveTaxPill(pill.getAttribute("data-qt-tax-pill"));
            });
        }

        if (taxAddCustomBtn && taxCustomBox) {
            taxAddCustomBtn.addEventListener("click", function () {
                taxCustomBox.classList.toggle("is-open");
                if (taxCustomBox.classList.contains("is-open") && taxCustomName) {
                    taxCustomName.focus();
                }
            });
        }

        if (taxCustomApply && taxCustomName) {
            taxCustomApply.addEventListener("click", function () {
                var val = String(taxCustomName.value || "").trim().slice(0, 40);
                if (!val) return;
                setModalActiveTaxPill(val);
                taxCustomName.value = "";
                if (taxCustomBox) taxCustomBox.classList.remove("is-open");
            });
        }

        if (taxPosSel) {
            taxPosSel.addEventListener("change", function () {
                var bizState = (docForm && docForm.getAttribute("data-biz-state") || "").trim().toLowerCase();
                var chosen = String(taxPosSel.value || "").trim().toLowerCase();
                if (bizState && chosen) {
                    var inter = bizState !== chosen;
                    if (modalIgstRadio) modalIgstRadio.checked = inter;
                    if (modalCgstRadio) modalCgstRadio.checked = !inter;
                }
            });
        }

        if (taxAddCessBtn && taxCessWrap) {
            taxAddCessBtn.addEventListener("click", function () {
                var opening = !taxCessWrap.classList.contains("is-open");
                taxCessWrap.classList.toggle("is-open", opening);
                if (opening && taxCessInp) {
                    taxCessInp.focus();
                    if (typeof taxCessInp.select === "function") taxCessInp.select();
                }
            });
        }

        if (taxCessRm && taxCessWrap) {
            taxCessRm.addEventListener("click", function () {
                if (taxCessInp) taxCessInp.value = "0";
                taxCessWrap.classList.remove("is-open");
            });
        }

        if (taxSaveBtn) {
            taxSaveBtn.addEventListener("click", function () {
                var igstCb = document.getElementById("fin-is-igst");
                var posVal = taxPosSel ? String(taxPosSel.value || "").trim() : "";
                var wantIgst = !!(modalIgstRadio && modalIgstRadio.checked);
                var cessOpen = !!(taxCessWrap && taxCessWrap.classList.contains("is-open"));
                var cRateVal = cessOpen ? Math.max(0, num(taxCessInp && taxCessInp.value, 0)) : 0;
                var rcmVal = !!(taxRcmChk && taxRcmChk.checked);

                if (igstCb) igstCb.checked = draftTaxType === "GST (India)" ? wantIgst : false;
                if (taxCfgInput) {
                    taxCfgInput.value = JSON.stringify({
                        tax_type: draftTaxType,
                        place_of_supply: posVal,
                        cess_rate: cRateVal,
                        reverse_charge: rcmVal,
                        is_configured: true,
                    });
                }
                if (typeof taxManualOverride !== "undefined") taxManualOverride = true;
                var placeBadgeEl = document.getElementById("qt-tax-place-badge");
                if (placeBadgeEl && posVal) {
                    var bizSt = (docForm && docForm.getAttribute("data-biz-state") || "").trim().toLowerCase();
                    if (draftTaxType.toUpperCase() === "NONE") {
                        placeBadgeEl.textContent = "Tax: None";
                    } else if (bizSt) {
                        placeBadgeEl.textContent = (bizSt !== posVal.toLowerCase())
                            ? ("Inter-state (" + posVal + ") · IGST")
                            : ("Intra-state (" + posVal + ") · CGST+SGST");
                    } else {
                        placeBadgeEl.textContent = "Supply: " + posVal;
                    }
                }
                recalcDocTotals();
                closeTaxModal();
            });
        }

        var chkTotQty = document.getElementById("qt-chk-total-qty");
        var rowTotQty = document.getElementById("qt-row-total-qty");
        if (chkTotQty && rowTotQty) {
            chkTotQty.addEventListener("change", function () {
                rowTotQty.style.display = chkTotQty.checked ? "flex" : "none";
                recalcDocTotals();
            });
        }
    }

    /* ── Refrens Quotation Studio Enhancements ────────────────────────── */
    var docTypeSel = document.getElementById("doc_type");
    var titleInp = document.getElementById("quotation_title");
    if (titleInp && docTypeSel) {
        titleInp.addEventListener("input", function () {
            var tv = String(titleInp.value || "").toLowerCase();
            docTypeSel.value = tv.indexOf("proforma") !== -1 ? "Proforma Invoice" : "Quotation";
        });
    }

    var nextNumBtn = document.getElementById("qt-btn-next-num");
    var qNumInp = document.getElementById("quotation_number");
    if (nextNumBtn && qNumInp) {
        nextNumBtn.addEventListener("click", function () {
            var endpoint = nextNumBtn.getAttribute("data-next-url");
            if (!endpoint) return;
            fetch(endpoint, { credentials: "same-origin" })
                .then(function (res) { return res.ok ? res.json() : null; })
                .then(function (data) {
                    if (data && data.number) qNumInp.value = data.number;
                })
                .catch(function () {});
        });
    }

    var issueDateInp = document.getElementById("issue_date");
    var dueDateInp = document.getElementById("due_date");
    document.querySelectorAll("[data-qt-valid-days]").forEach(function (chip) {
        chip.addEventListener("click", function () {
            if (!dueDateInp) return;
            var days = parseInt(chip.getAttribute("data-qt-valid-days") || "30", 10);
            var baseStr = issueDateInp && issueDateInp.value ? issueDateInp.value : "";
            var dt = baseStr ? new Date(baseStr + "T00:00:00") : new Date();
            if (isNaN(dt.getTime())) dt = new Date();
            dt.setDate(dt.getDate() + days);
            var y = dt.getFullYear();
            var m = String(dt.getMonth() + 1).padStart(2, "0");
            var d = String(dt.getDate()).padStart(2, "0");
            dueDateInp.value = y + "-" + m + "-" + d;
            document.querySelectorAll("[data-qt-valid-days]").forEach(function (c) {
                c.classList.toggle("is-active", c === chip);
            });
        });
    });

    var qtUnifiedSel = document.getElementById("qt-unified-client-select");
    var qtCustIdInp = document.getElementById("customer_id");
    var qtLeadIdInp = document.getElementById("lead_id");
    var qtAccClientIdInp = document.getElementById("acc_client_id");
    var qtCustSearch = document.getElementById("qt-customer-search");
    var qtCustPreview = document.getElementById("qt-client-preview");
    var qtPlaceBadge = document.getElementById("qt-tax-place-badge");
    var isIgstCheckbox = document.getElementById("fin-is-igst");
    var taxManualOverride = false;
    document.querySelectorAll("[data-qt-tax-mode]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            taxManualOverride = true;
            var igst = btn.getAttribute("data-qt-tax-mode") === "igst";
            if (isIgstCheckbox) isIgstCheckbox.checked = igst;
            document.querySelectorAll("[data-qt-tax-mode]").forEach(function (b) {
                b.classList.toggle("is-active", b === btn);
            });
            recalcDocTotals();
        });
    });

    function syncTaxSwitchButtons() {
        var igst = !!(isIgstCheckbox && isIgstCheckbox.checked);
        document.querySelectorAll("[data-qt-tax-mode]").forEach(function (b) {
            var want = b.getAttribute("data-qt-tax-mode") === "igst";
            b.classList.toggle("is-active", want === igst);
        });
    }
    if (isIgstCheckbox) {
        isIgstCheckbox.addEventListener("change", function () {
            taxManualOverride = true;
            syncTaxSwitchButtons();
            recalcDocTotals();
        });
    }

    function applyUnifiedSelectionToHiddenFields() {
        if (!qtUnifiedSel) return;
        var val = String(qtUnifiedSel.value || "");
        var opt = qtUnifiedSel.options[qtUnifiedSel.selectedIndex];
        if (!val) {
            if (qtCustIdInp) qtCustIdInp.value = "";
            if (qtLeadIdInp) qtLeadIdInp.value = "";
            if (qtAccClientIdInp) qtAccClientIdInp.value = "";
            saveStudioConfig(function (c) { c.client_override = {}; });
            return;
        }
        var parts = val.split(":");
        var kind = parts[0];
        var recId = parts[1] || "";
        if (kind === "customer") {
            if (qtCustIdInp) qtCustIdInp.value = recId;
            if (qtLeadIdInp) qtLeadIdInp.value = "";
            if (qtAccClientIdInp) qtAccClientIdInp.value = "";
            saveStudioConfig(function (c) { c.client_override = {}; });
        } else if (kind === "lead") {
            if (qtCustIdInp) qtCustIdInp.value = (opt && opt.dataset.convertedCustId) ? opt.dataset.convertedCustId : "";
            if (qtLeadIdInp) qtLeadIdInp.value = recId;
            if (qtAccClientIdInp) qtAccClientIdInp.value = "";
            saveStudioConfig(function (c) { c.client_override = {}; });
        } else if (kind === "acc_client" && opt) {
            if (qtCustIdInp) qtCustIdInp.value = "";
            if (qtLeadIdInp) qtLeadIdInp.value = "";
            if (qtAccClientIdInp) qtAccClientIdInp.value = recId;
            var ds = opt.dataset;
            saveStudioConfig(function (c) {
                c.client_override = {
                    acc_client_id: recId,
                    source_type: "acc_client",
                    company: ds.company || "",
                    name: ds.name || "",
                    phone: ds.phone || "",
                    email: ds.email || "",
                    gstin: ds.gstin || "",
                    pan: ds.pan || "",
                    address: ds.address || "",
                    city: ds.city || "",
                    state: ds.state || "",
                    pincode: ds.pincode || "",
                };
            });
        }
    }

    function updateClientPreviewCard(applyAutoTax) {
        if (!qtCustPreview) return;
        var cfgNow = getTaxConfig();
        var ov = (cfgNow && cfgNow.client_override && (cfgNow.client_override.company || cfgNow.client_override.name)) ? cfgNow.client_override : null;
        var opt = qtUnifiedSel && qtUnifiedSel.options[qtUnifiedSel.selectedIndex];
        var d = null;
        if (opt && opt.value) {
            d = opt.dataset;
        } else if (ov) {
            d = ov;
        }

        var emptyBox = document.getElementById("qt-client-empty-state");
        var clearOvBtn = document.getElementById("qt-btn-clear-client");
        if (clearOvBtn) clearOvBtn.classList.toggle("qt-col-hidden", !d);

        var oldDataWrap = document.getElementById("qt-client-filled-box");
        if (oldDataWrap) oldDataWrap.remove();

        if (!d) {
            if (emptyBox) emptyBox.style.display = "flex";
            if (qtPlaceBadge) qtPlaceBadge.textContent = "Supply: Auto";
            return;
        }
        if (emptyBox) emptyBox.style.display = "none";

        var fillWrap = document.createElement("div");
        fillWrap.id = "qt-client-filled-box";

        var headRow = document.createElement("div");
        headRow.className = "qt-client-head-row";
        var strongEl = document.createElement("strong");
        strongEl.textContent = d.company || d.name || "Client";
        headRow.appendChild(strongEl);
        var srcBadge = document.createElement("span");
        srcBadge.className = "ws-badge ws-badge--info";
        srcBadge.textContent = d.sourceType || (d.source_type === "acc_client" ? "Accounts Client" : "Client");
        headRow.appendChild(srcBadge);
        fillWrap.appendChild(headRow);

        var grid = document.createElement("div");
        grid.className = "qt-client-detail-grid";

        function addDetail(label, val, fullRow) {
            if (!val) return;
            var item = document.createElement("div");
            item.className = "qt-client-detail-item" + (fullRow ? " qt-client-detail-item--full" : "");
            var lblSpan = document.createElement("span");
            lblSpan.className = "qt-client-detail-lbl";
            lblSpan.textContent = label + ":";
            var valSpan = document.createElement("span");
            valSpan.textContent = val;
            item.appendChild(lblSpan);
            item.appendChild(valSpan);
            grid.appendChild(item);
        }

        addDetail("Contact", d.name || "", false);
        addDetail("Phone", d.phone || "", false);
        addDetail("Email", d.email || "", false);
        addDetail("GSTIN", d.gstin || "", false);
        addDetail("PAN", d.pan || "", false);
        addDetail("Trade Name", d.tradeName || d.trade_name || "", false);
        addDetail("Lead Status", d.status || "", false);
        var addrParts = [d.address, d.city, d.state, d.pincode].filter(Boolean).join(", ");
        addDetail("Address", addrParts, true);

        fillWrap.appendChild(grid);
        qtCustPreview.appendChild(fillWrap);

        var bizState = (docForm && docForm.getAttribute("data-biz-state") || "").trim().toLowerCase();
        var custState = (d.state || "").trim().toLowerCase();
        if (bizState && custState) {
            var interState = bizState !== custState;
            if (qtPlaceBadge) {
                qtPlaceBadge.textContent = interState
                    ? ("Inter-state (" + d.state + ") · IGST")
                    : ("Intra-state (" + d.state + ") · CGST+SGST");
            }
            if (applyAutoTax && !taxManualOverride && isIgstCheckbox) {
                isIgstCheckbox.checked = interState;
                syncTaxSwitchButtons();
                var posSelSync = document.getElementById("qt-tax-pos-select");
                var taxCfgInpSync = document.getElementById("qt-tax-config-input");
                if (posSelSync && d.state) {
                    Array.from(posSelSync.options).forEach(function (o) {
                        if (o.value.toLowerCase() === custState) posSelSync.value = o.value;
                    });
                }
                if (taxCfgInpSync && d.state) {
                    var cObj = getTaxConfig();
                    cObj.place_of_supply = d.state;
                    taxCfgInpSync.value = JSON.stringify(cObj);
                }
                recalcDocTotals();
            }
        } else if (qtPlaceBadge) {
            qtPlaceBadge.textContent = d.state ? ("Client State: " + d.state) : "Supply: Standard";
        }
    }

    if (qtUnifiedSel) {
        qtUnifiedSel.addEventListener("change", function () {
            applyUnifiedSelectionToHiddenFields();
            updateClientPreviewCard(true);
        });
        updateClientPreviewCard(false);
    }
    if (qtCustSearch && qtUnifiedSel) {
        qtCustSearch.addEventListener("input", function () {
            var q = qtCustSearch.value.trim().toLowerCase();
            Array.from(qtUnifiedSel.options).forEach(function (opt, idx) {
                if (idx === 0) { opt.hidden = false; return; }
                var hay = [opt.textContent, opt.dataset.gstin, opt.dataset.phone, opt.dataset.email, opt.dataset.city, opt.dataset.state].join(" ").toLowerCase();
                opt.hidden = !!q && hay.indexOf(q) === -1;
            });
        });
    }

    var saveDraftBtn = document.getElementById("qt-btn-save-draft");
    var saveDraftBottomBtn = document.getElementById("qt-btn-save-draft-bottom");
    var qStatusSel = document.getElementById("q_status_sel");
    [saveDraftBtn, saveDraftBottomBtn].forEach(function (btn) {
        if (btn && qStatusSel) {
            btn.addEventListener("click", function () {
                qStatusSel.value = "Draft";
            });
        }
    });

    /* ── Complete Refrens Studio Helpers & State Sync ─────────────────── */
    function saveStudioConfig(mutator) {
        var inp = document.getElementById("qt-tax-config-input");
        if (!inp) return;
        var cfg = getTaxConfig();
        mutator(cfg);
        cfg.is_configured = true;
        inp.value = JSON.stringify(cfg);
    }

    var qtCurrencySel = document.getElementById("qt-currency-select");
    function syncCurrencyUI(persistConfig) {
        if (!qtCurrencySel) return;
        var cur = getActiveCurrency();
        var sumCodeEl = document.getElementById("qt-sum-currency-code");
        var advSymEl = document.getElementById("qt-adv-cur-sym");
        if (sumCodeEl) sumCodeEl.textContent = cur.code;
        if (advSymEl) advSymEl.textContent = cur.symbol;
        var sampleIn = document.getElementById("qt-num-sample-in");
        var sampleUs = document.getElementById("qt-num-sample-us");
        var customSymInp = document.getElementById("qt-num-custom-sym");
        var previewSym = (customSymInp && customSymInp.value.trim()) ? customSymInp.value.trim() : cur.symbol;
        var previewSep = previewSym.length > 1 && /^[A-Za-z.]+$/.test(previewSym) ? " " : "";
        if (sampleIn) sampleIn.textContent = previewSym + previewSep + "1,23,45,679";
        if (sampleUs) sampleUs.textContent = previewSym + previewSep + "12,345,679";
        document.querySelectorAll('#fin-total-discount-type option[value="flat"], #qt-chg-type-sel option[value="flat"], .qt-chg-row-type option[value="flat"], .fin-disc-type option[value="flat"]').forEach(function (opt) {
            opt.textContent = cur.symbol;
        });
        var chgTpl = document.getElementById("qt-chg-row-template");
        if (chgTpl && chgTpl.content) {
            chgTpl.content.querySelectorAll('.qt-chg-row-type option[value="flat"]').forEach(function (opt) {
                opt.textContent = cur.symbol;
            });
        }
        if (templateRow && templateRow.content) {
            templateRow.content.querySelectorAll('.fin-disc-type option[value="flat"]').forEach(function (opt) {
                opt.textContent = cur.symbol;
            });
        }
        if (persistConfig) {
            saveStudioConfig(function (c) {
                c.currency = cur.code;
                c.currency_symbol = cur.symbol;
                c.currency_name = cur.name;
            });
        }
        recalcDocTotals();
    }
    if (qtCurrencySel) {
        qtCurrencySel.addEventListener("change", function () {
            syncCurrencyUI(true);
        });
        syncCurrencyUI(false);
    }

    // Number and Currency Format Modal (#qt-num-modal-backdrop)
    (function () {
        var numBtn = document.getElementById("qt-btn-cfg-num");
        var numBackdrop = document.getElementById("qt-num-modal-backdrop");
        var numCloseBtn = document.getElementById("qt-num-modal-close");
        var numSaveBtn = document.getElementById("qt-num-modal-save");
        var numCountrySel = document.getElementById("qt-num-country-select");
        var numCustomSymInp = document.getElementById("qt-num-custom-sym");
        var numRoundQtyChk = document.getElementById("qt-num-round-qty");
        var numRoundRateChk = document.getElementById("qt-num-round-rate");
        var numCards = document.querySelectorAll("[data-qt-num-card]");

        if (!numBackdrop) return;

        function refreshNumModalSamples() {
            var cur = getActiveCurrency();
            var sym = (numCustomSymInp && numCustomSymInp.value.trim()) ? numCustomSymInp.value.trim() : cur.baseSymbol;
            var sep = sym.length > 1 && /^[A-Za-z.]+$/.test(sym) ? " " : "";
            var sIn = document.getElementById("qt-num-sample-in");
            var sUs = document.getElementById("qt-num-sample-us");
            if (sIn) sIn.textContent = sym + sep + "1,23,45,679";
            if (sUs) sUs.textContent = sym + sep + "12,345,679";
        }

        function setCardHighlight(fmt) {
            numCards.forEach(function (card) {
                var val = card.getAttribute("data-qt-num-card");
                var radio = card.querySelector('input[type="radio"]');
                var isMatch = val === fmt;
                card.classList.toggle("is-selected", isMatch);
                if (radio) radio.checked = isMatch;
            });
        }

        function openNumModal() {
            var prefs = getActiveNumberPrefs();
            if (prefs.numberFormat === "en-IN" || prefs.numberFormat === "en-US") {
                setCardHighlight(prefs.numberFormat);
                if (numCountrySel) numCountrySel.value = "";
            } else {
                setCardHighlight("");
                if (numCountrySel) numCountrySel.value = prefs.numberFormat;
            }
            document.querySelectorAll('input[name="qt_num_decimals"]').forEach(function (r) {
                r.checked = r.value === prefs.decimalMode;
            });
            if (numRoundQtyChk) numRoundQtyChk.checked = !!prefs.roundQuantity;
            if (numRoundRateChk) numRoundRateChk.checked = !!prefs.roundRate;
            if (numCustomSymInp) numCustomSymInp.value = prefs.customSymbol || "";
            refreshNumModalSamples();
            numBackdrop.classList.add("is-open");
        }

        function closeNumModal() {
            numBackdrop.classList.remove("is-open");
        }

        if (numBtn) numBtn.addEventListener("click", openNumModal);
        if (numCloseBtn) numCloseBtn.addEventListener("click", closeNumModal);
        numBackdrop.addEventListener("click", function (ev) {
            if (ev.target === numBackdrop) closeNumModal();
        });
        document.addEventListener("keydown", function (ev) {
            if (ev.key === "Escape" && numBackdrop.classList.contains("is-open")) {
                closeNumModal();
            }
        });

        numCards.forEach(function (card) {
            card.addEventListener("click", function () {
                var fmt = card.getAttribute("data-qt-num-card") || "en-IN";
                setCardHighlight(fmt);
                if (numCountrySel) numCountrySel.value = "";
            });
        });

        if (numCountrySel) {
            numCountrySel.addEventListener("change", function () {
                var val = numCountrySel.value;
                if (val === "en-IN" || val === "en-US") {
                    setCardHighlight(val);
                } else if (val) {
                    setCardHighlight("");
                }
            });
        }

        if (numCustomSymInp) {
            numCustomSymInp.addEventListener("input", refreshNumModalSamples);
        }

        if (numSaveBtn) {
            numSaveBtn.addEventListener("click", function () {
                var chosenFmt = "en-IN";
                if (numCountrySel && numCountrySel.value) {
                    chosenFmt = numCountrySel.value;
                } else {
                    var checkedSys = document.querySelector('input[name="qt_num_system"]:checked');
                    if (checkedSys && checkedSys.value) chosenFmt = checkedSys.value;
                }
                var checkedDec = document.querySelector('input[name="qt_num_decimals"]:checked');
                var decMode = checkedDec ? checkedDec.value : "default";
                var effDec = (decMode === "0" || decMode === "1" || decMode === "2" || decMode === "3" || decMode === "4")
                    ? parseInt(decMode, 10)
                    : 2;
                var customSym = numCustomSymInp ? String(numCustomSymInp.value || "").trim().slice(0, 16) : "";
                var roundQty = !!(numRoundQtyChk && numRoundQtyChk.checked);
                var roundRate = !!(numRoundRateChk && numRoundRateChk.checked);

                qtDecimals = effDec;
                saveStudioConfig(function (c) {
                    c.number_format = chosenFmt;
                    c.decimal_mode = decMode;
                    c.decimals = effDec;
                    c.round_quantity = roundQty;
                    c.round_rate = roundRate;
                    c.custom_currency_symbol = customSym;
                });
                syncCurrencyUI(true);
                closeNumModal();
            });
        }
    })();

    // 1. Header Title Pencil, Subtitle, Suggest No, Clear Due Date & Clear Field Buttons
    var titleEditBtn = document.getElementById("qt-title-edit-btn");
    if (titleEditBtn && titleInp) {
        titleEditBtn.addEventListener("click", function () {
            titleInp.focus();
            if (typeof titleInp.select === "function") titleInp.select();
        });
    }
    var addSubBtn = document.getElementById("qt-btn-add-subtitle");
    var subWrap = document.getElementById("qt-subtitle-wrap");
    var subInp = document.getElementById("qt-subtitle-input");
    var subRm = document.getElementById("qt-subtitle-rm");
    if (addSubBtn && subWrap) {
        addSubBtn.addEventListener("click", function () {
            subWrap.classList.add("is-open");
            if (subInp) subInp.focus();
        });
    }
    if (subInp) {
        subInp.addEventListener("input", function () {
            saveStudioConfig(function (c) { c.subtitle = subInp.value; });
        });
    }
    if (subRm && subWrap) {
        subRm.addEventListener("click", function () {
            if (subInp) subInp.value = "";
            subWrap.classList.remove("is-open");
            saveStudioConfig(function (c) { c.subtitle = ""; });
        });
    }

    var suggestNumBtn = document.getElementById("qt-suggest-num-btn");
    if (suggestNumBtn && qNumInp) {
        suggestNumBtn.addEventListener("click", function () {
            var sNum = suggestNumBtn.getAttribute("data-suggest-num") || "";
            if (sNum) qNumInp.value = sNum;
        });
    }
    var clearDueBtn = document.getElementById("qt-clear-due-date");
    if (clearDueBtn && dueDateInp) {
        clearDueBtn.addEventListener("click", function () {
            dueDateInp.value = "";
            document.querySelectorAll("[data-qt-valid-days]").forEach(function (c) { c.classList.remove("is-active"); });
        });
    }
    document.querySelectorAll("[data-qt-clear-input]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            var tId = btn.getAttribute("data-qt-clear-input");
            var target = tId ? document.getElementById(tId) : null;
            if (target) target.value = "";
        });
    });

    // Dynamic Key-Value Builders (Header Custom Fields, Summary Custom Fields, Additional Info)
    function initKvBuilder(listId, addBtnId, cfgKey, labelPh, valuePh) {
        var listEl = document.getElementById(listId);
        var addEl = document.getElementById(addBtnId);
        if (!listEl || !addEl) return;

        function syncList() {
            var arr = [];
            listEl.querySelectorAll("[data-kv-row]").forEach(function (row) {
                var lbl = (row.querySelector("[data-kv-lbl]") || {}).value || "";
                var val = (row.querySelector("[data-kv-val]") || {}).value || "";
                if (lbl.trim() || val.trim()) arr.push({ label: lbl.trim(), value: val.trim() });
            });
            saveStudioConfig(function (c) { c[cfgKey] = arr; });
        }

        function appendRow(lblVal, valVal, focusNew) {
            var row = document.createElement("div");
            row.className = "qt-kv-row";
            row.setAttribute("data-kv-row", "1");

            var lblInp = document.createElement("input");
            lblInp.type = "text";
            lblInp.className = "qt-kv-underline";
            lblInp.setAttribute("data-kv-lbl", "1");
            lblInp.placeholder = labelPh;
            lblInp.value = lblVal || "";

            var valInp = document.createElement("input");
            valInp.type = "text";
            valInp.className = "qt-kv-underline";
            valInp.setAttribute("data-kv-val", "1");
            valInp.placeholder = valuePh;
            valInp.value = valVal || "";

            var rm = document.createElement("button");
            rm.type = "button";
            rm.className = "qt-sum-rm-btn";
            rm.textContent = "×";
            rm.addEventListener("click", function () {
                row.remove();
                syncList();
            });
            lblInp.addEventListener("input", syncList);
            valInp.addEventListener("input", syncList);

            row.appendChild(lblInp);
            row.appendChild(valInp);
            row.appendChild(rm);
            listEl.appendChild(row);
            if (focusNew) lblInp.focus();
        }

        var initCfg = getTaxConfig();
        (initCfg[cfgKey] || []).forEach(function (item) {
            appendRow(item.label, item.value, false);
        });
        addEl.addEventListener("click", function () {
            appendRow("", "", true);
        });
    }

    initKvBuilder("qt-sum-custom-list", "qt-btn-add-sum-field", "summary_custom_fields", "Label (e.g. Round Off)", "Amount / Value");

    // 1b. Searchable Header Custom Fields Picker (+ Add Custom Fields -> Measurements/Quote Level rows)
    (function initHeaderCustomFieldPicker() {
        var wrap = document.getElementById("qt-header-cf-wrap");
        var listEl = document.getElementById("qt-custom-header-list");
        var toggleBtn = document.getElementById("qt-btn-add-header-field");
        var dropdown = document.getElementById("qt-header-cf-dropdown");
        var searchInp = document.getElementById("qt-header-cf-search");
        var optsBox = document.getElementById("qt-header-cf-opts");
        var createBtn = document.getElementById("qt-header-cf-create");
        if (!wrap || !listEl || !toggleBtn || !dropdown || !searchInp || !optsBox || !createBtn) return;

        var catalog = [];
        try {
            catalog = JSON.parse(wrap.getAttribute("data-qt-fields-catalog") || "[]");
        } catch (_e) { catalog = []; }
        var activeKeys = new Set();

        function syncAdhocHeaderFields() {
            var arr = [];
            listEl.querySelectorAll("[data-qt-adhoc-row]").forEach(function (row) {
                var lbl = row.getAttribute("data-qt-adhoc-lbl") || "";
                var val = (row.querySelector("input.qt-kv-underline") || {}).value || "";
                if (lbl.trim()) arr.push({ label: lbl.trim(), value: val.trim() });
            });
            saveStudioConfig(function (c) { c.custom_header_fields = arr; });
        }

        function addHeaderFieldRow(spec, focusInput) {
            var key = spec.key || ("custom_" + String(spec.label || "").toLowerCase().replace(/[^a-z0-9]+/g, "_"));
            if (activeKeys.has(key)) return;
            activeKeys.add(key);

            var row = document.createElement("div");
            row.className = "qt-kv-row";
            row.setAttribute("data-qt-header-key", key);

            var lblEl = document.createElement("label");
            lblEl.className = "qt-kv-label";
            lblEl.textContent = spec.label || key;

            var inpEl = document.createElement("input");
            inpEl.type = "text";
            inpEl.className = "qt-kv-underline";
            inpEl.placeholder = "Enter value";
            inpEl.value = spec.value || "";

            if (spec.cf_id) {
                var hidId = document.createElement("input");
                hidId.type = "hidden";
                hidId.name = "custom_field_id[]";
                hidId.value = String(spec.cf_id);
                row.appendChild(hidId);
                inpEl.name = "custom_field_value[]";
            } else if (spec.input_name) {
                inpEl.name = spec.input_name;
            } else {
                row.setAttribute("data-qt-adhoc-row", "1");
                row.setAttribute("data-qt-adhoc-lbl", spec.label || key);
                inpEl.addEventListener("input", function () {
                    if (spec.sync_id) {
                        var targetEl = document.getElementById(spec.sync_id);
                        if (targetEl) targetEl.value = inpEl.value;
                    }
                    syncAdhocHeaderFields();
                });
            }

            if (spec.sync_id && !inpEl.value) {
                var initTarget = document.getElementById(spec.sync_id);
                if (initTarget && initTarget.value) inpEl.value = initTarget.value;
            }

            var rmBtn = document.createElement("button");
            rmBtn.type = "button";
            rmBtn.className = "qt-sum-rm-btn";
            rmBtn.title = "Remove " + (spec.label || key);
            rmBtn.textContent = "×";
            rmBtn.addEventListener("click", function () {
                activeKeys.delete(key);
                if (spec.sync_id) {
                    var targetEl = document.getElementById(spec.sync_id);
                    if (targetEl) targetEl.value = "";
                }
                row.remove();
                syncAdhocHeaderFields();
                renderDropdownOptions();
            });

            row.appendChild(lblEl);
            row.appendChild(inpEl);
            row.appendChild(rmBtn);
            listEl.appendChild(row);
            if (!spec.cf_id && !spec.input_name) syncAdhocHeaderFields();
            if (focusInput) inpEl.focus();
        }

        function renderDropdownOptions() {
            var q = String(searchInp.value || "").trim().toLowerCase();
            optsBox.innerHTML = "";
            var avail = catalog.filter(function (item) {
                if (activeKeys.has(item.key)) return false;
                if (!q) return true;
                return (item.label || "").toLowerCase().indexOf(q) !== -1 || (item.key || "").toLowerCase().indexOf(q) !== -1;
            });
            var exactMatch = catalog.some(function (item) {
                return (item.label || "").toLowerCase() === q;
            }) || activeKeys.has("custom_" + q.replace(/[^a-z0-9]+/g, "_"));

            if (!avail.length && !q) {
                var emptyDiv = document.createElement("div");
                emptyDiv.className = "qt-header-cf-empty";
                emptyDiv.textContent = "All preset fields added. Type above to create a new field.";
                optsBox.appendChild(emptyDiv);
            } else {
                avail.forEach(function (item) {
                    var optBtn = document.createElement("button");
                    optBtn.type = "button";
                    optBtn.className = "qt-header-cf-opt";
                    optBtn.setAttribute("data-qt-cf-opt", item.key);
                    var spanLbl = document.createElement("span");
                    spanLbl.textContent = item.label;
                    var spanPlus = document.createElement("span");
                    spanPlus.textContent = "+ Add";
                    spanPlus.style.fontSize = "11px";
                    spanPlus.style.color = "var(--lc-muted)";
                    optBtn.appendChild(spanLbl);
                    optBtn.appendChild(spanPlus);
                    optBtn.addEventListener("click", function () {
                        addHeaderFieldRow(item, true);
                        closeDropdown();
                    });
                    optsBox.appendChild(optBtn);
                });
            }

            if (q && !exactMatch) {
                var rawLabel = String(searchInp.value || "").trim();
                createBtn.textContent = '+ Add "' + rawLabel + '" as New Field';
                createBtn.classList.add("is-open");
            } else {
                createBtn.classList.remove("is-open");
            }
        }

        function openDropdown() {
            dropdown.classList.add("is-open");
            toggleBtn.setAttribute("aria-expanded", "true");
            searchInp.value = "";
            renderDropdownOptions();
            searchInp.focus();
        }

        function closeDropdown() {
            dropdown.classList.remove("is-open");
            toggleBtn.setAttribute("aria-expanded", "false");
        }

        toggleBtn.addEventListener("click", function (ev) {
            ev.stopPropagation();
            if (dropdown.classList.contains("is-open")) closeDropdown();
            else openDropdown();
        });
        searchInp.addEventListener("input", renderDropdownOptions);
        searchInp.addEventListener("keydown", function (ev) {
            if (ev.key === "Enter") {
                ev.preventDefault();
                var firstOpt = optsBox.querySelector("[data-qt-cf-opt]");
                if (firstOpt && !createBtn.classList.contains("is-open")) {
                    firstOpt.click();
                } else if (createBtn.classList.contains("is-open")) {
                    createBtn.click();
                } else if (firstOpt) {
                    firstOpt.click();
                }
            } else if (ev.key === "Escape") {
                closeDropdown();
            }
        });
        createBtn.addEventListener("click", function () {
            var rawLabel = String(searchInp.value || "").trim().slice(0, 80);
            if (!rawLabel) return;
            addHeaderFieldRow({
                key: "custom_" + rawLabel.toLowerCase().replace(/[^a-z0-9]+/g, "_"),
                label: rawLabel,
                cf_id: null,
                input_name: "",
                sync_id: "",
                value: "",
            }, true);
            closeDropdown();
        });
        document.addEventListener("click", function (ev) {
            if (!wrap.contains(ev.target)) closeDropdown();
        });

        // Pre-populate saved/active fields on load (e.g. Edit mode or restored draft)
        catalog.forEach(function (item) {
            if (item.selected) addHeaderFieldRow(item, false);
        });
        var initCfg = getTaxConfig();
        (initCfg.custom_header_fields || []).forEach(function (ch) {
            var matchedCat = catalog.find(function (c) {
                return (c.label || "").toLowerCase() === String(ch.label || "").toLowerCase();
            });
            if (matchedCat) {
                matchedCat.value = ch.value || matchedCat.value;
                addHeaderFieldRow(matchedCat, false);
            } else if (ch.label) {
                addHeaderFieldRow({
                    key: "custom_" + String(ch.label).toLowerCase().replace(/[^a-z0-9]+/g, "_"),
                    label: ch.label,
                    cf_id: null,
                    input_name: "",
                    sync_id: "",
                    value: ch.value || "",
                }, false);
            }
        });
    })();

    // 2. Header Banner & Business Logo Preview & Remove
    var bannerInp = document.getElementById("qt-header-banner-inp");
    var bannerImg = document.getElementById("qt-banner-img");
    var bannerEmpty = document.getElementById("qt-banner-empty");
    var bannerRmBtn = document.getElementById("qt-banner-remove-btn");
    if (bannerInp && bannerImg) {
        bannerInp.addEventListener("change", function () {
            var f = bannerInp.files && bannerInp.files[0];
            if (f && f.type && f.type.indexOf("image/") === 0) {
                bannerImg.src = URL.createObjectURL(f);
                bannerImg.classList.remove("qt-col-hidden");
                bannerImg.style.display = "block";
                if (bannerEmpty) {
                    bannerEmpty.classList.add("qt-col-hidden");
                    bannerEmpty.style.display = "none";
                }
                saveStudioConfig(function (c) { c.hide_banner = false; });
            }
        });
    }
    if (bannerRmBtn) {
        bannerRmBtn.addEventListener("click", function () {
            if (bannerInp) bannerInp.value = "";
            if (bannerImg) {
                bannerImg.removeAttribute("src");
                bannerImg.classList.add("qt-col-hidden");
                bannerImg.style.display = "none";
            }
            if (bannerEmpty) {
                bannerEmpty.textContent = "Header Banner Hidden";
                bannerEmpty.classList.remove("qt-col-hidden");
                bannerEmpty.style.display = "block";
            }
            saveStudioConfig(function (c) { c.hide_banner = true; c.banner_path = ""; });
        });
    }

    var logoInp = document.getElementById("qt-header-logo-inp");
    var logoImg = document.getElementById("qt-logo-img");
    var logoEmpty = document.getElementById("qt-logo-empty");
    var logoRmBtn = document.getElementById("qt-logo-remove-btn");
    if (logoInp && logoImg) {
        logoInp.addEventListener("change", function () {
            var f = logoInp.files && logoInp.files[0];
            if (f && f.type && f.type.indexOf("image/") === 0) {
                logoImg.src = URL.createObjectURL(f);
                logoImg.classList.remove("qt-col-hidden");
                logoImg.style.display = "block";
                if (logoEmpty) {
                    logoEmpty.classList.add("qt-col-hidden");
                    logoEmpty.style.display = "none";
                }
                saveStudioConfig(function (c) { c.hide_logo = false; });
            }
        });
    }
    if (logoRmBtn) {
        logoRmBtn.addEventListener("click", function () {
            if (logoInp) logoInp.value = "";
            if (logoImg) {
                logoImg.removeAttribute("src");
                logoImg.classList.add("qt-col-hidden");
                logoImg.style.display = "none";
            }
            if (logoEmpty) {
                logoEmpty.textContent = "Logo Hidden";
                logoEmpty.classList.remove("qt-col-hidden");
                logoEmpty.style.display = "block";
            }
            saveStudioConfig(function (c) { c.hide_logo = true; c.logo_path = ""; });
        });
    }

    // 3. Quotation From Inline Override
    var fromEditBtn = document.getElementById("qt-btn-edit-from");
    var fromEditDrawer = document.getElementById("qt-from-edit-drawer");
    var fromEditDone = document.getElementById("qt-from-edit-done");
    if (fromEditBtn && fromEditDrawer) {
        fromEditBtn.addEventListener("click", function () {
            fromEditDrawer.classList.toggle("is-open");
        });
    }
    if (fromEditDone && fromEditDrawer) {
        fromEditDone.addEventListener("click", function () {
            var fn = (document.getElementById("qt-from-edit-name") || {}).value || "";
            var fs = (document.getElementById("qt-from-edit-state") || {}).value || "";
            var fg = (document.getElementById("qt-from-edit-gstin") || {}).value || "";
            var fp = (document.getElementById("qt-from-edit-pan") || {}).value || "";
            var fe = (document.getElementById("qt-from-edit-email") || {}).value || "";
            var fph = (document.getElementById("qt-from-edit-phone") || {}).value || "";
            var fa = (document.getElementById("qt-from-edit-addr") || {}).value || "";
            var pn = document.getElementById("qt-from-pill-name");
            var dn = document.getElementById("qt-from-disp-name");
            var da = document.getElementById("qt-from-disp-addr");
            var ds = document.getElementById("qt-from-disp-state");
            var dg = document.getElementById("qt-from-disp-gst");
            var dc = document.getElementById("qt-from-disp-contact");
            if (pn) pn.textContent = fn;
            if (dn) dn.textContent = fn;
            if (da) da.textContent = fa;
            if (ds) ds.textContent = fs ? ("State: " + fs) : "";
            if (dg) dg.textContent = [fg ? ("GSTIN: " + fg) : "", fp ? ("PAN: " + fp) : ""].filter(Boolean).join(" · ");
            if (dc) dc.textContent = [fe, fph].filter(Boolean).join(" · ");
            if (docForm && fs) docForm.setAttribute("data-biz-state", fs);
            saveStudioConfig(function (c) {
                c.from_override = { name: fn, state: fs, gstin: fg, pan: fp, email: fe, phone: fph, address: fa };
            });
            fromEditDrawer.classList.remove("is-open");
        });
    }

    // 4. Create New Client Modal (Saved directly in acc_client)
    var cliModalBackdrop = document.getElementById("qt-client-modal-backdrop");
    var addClientBtn = document.getElementById("qt-btn-add-client");
    var editClientBtn = document.getElementById("qt-btn-edit-client");
    var clearClientBtn = document.getElementById("qt-btn-clear-client");
    var cliCloseBtn = document.getElementById("qt-client-modal-close");
    var cliCancelBtn = document.getElementById("qt-client-modal-cancel");
    var cliSaveBtn = document.getElementById("qt-client-modal-save");
    var cliErrBox = document.getElementById("qt-cli-error");

    function openClientModal() {
        if (cliErrBox) {
            cliErrBox.textContent = "";
            cliErrBox.classList.add("qt-col-hidden");
        }
        if (cliModalBackdrop) cliModalBackdrop.classList.add("is-open");
    }
    function closeClientModal() {
        if (cliModalBackdrop) cliModalBackdrop.classList.remove("is-open");
    }
    if (addClientBtn) addClientBtn.addEventListener("click", openClientModal);
    if (editClientBtn) editClientBtn.addEventListener("click", openClientModal);
    if (cliCloseBtn) cliCloseBtn.addEventListener("click", closeClientModal);
    if (cliCancelBtn) cliCancelBtn.addEventListener("click", closeClientModal);
    if (cliModalBackdrop) {
        cliModalBackdrop.addEventListener("click", function (ev) {
            if (ev.target === cliModalBackdrop) closeClientModal();
        });
    }
    if (cliSaveBtn && cliModalBackdrop) {
        cliSaveBtn.addEventListener("click", function () {
            var payload = {
                company: ((document.getElementById("qt-cli-company") || {}).value || "").trim(),
                name: ((document.getElementById("qt-cli-name") || {}).value || "").trim(),
                phone: ((document.getElementById("qt-cli-phone") || {}).value || "").trim(),
                email: ((document.getElementById("qt-cli-email") || {}).value || "").trim(),
                gstin: ((document.getElementById("qt-cli-gstin") || {}).value || "").trim(),
                pan: ((document.getElementById("qt-cli-pan") || {}).value || "").trim(),
                state: ((document.getElementById("qt-cli-state") || {}).value || "").trim(),
                address: ((document.getElementById("qt-cli-address") || {}).value || "").trim(),
                city: ((document.getElementById("qt-cli-city") || {}).value || "").trim(),
                pincode: ((document.getElementById("qt-cli-pincode") || {}).value || "").trim(),
            };
            if (!payload.company && !payload.name) {
                if (cliErrBox) {
                    cliErrBox.textContent = "Please enter Contact Name or Company Name.";
                    cliErrBox.classList.remove("qt-col-hidden");
                }
                return;
            }
            var createUrl = cliModalBackdrop.getAttribute("data-create-url");
            var csrf = cliModalBackdrop.getAttribute("data-csrf") || "";
            if (!createUrl) return;
            cliSaveBtn.disabled = true;
            fetch(createUrl, {
                method: "POST",
                credentials: "same-origin",
                headers: { "X-CSRFToken": csrf, "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            })
                .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
                .then(function (res) {
                    cliSaveBtn.disabled = false;
                    if (!res.ok || !res.data || !res.data.success) {
                        if (cliErrBox) {
                            cliErrBox.textContent = (res.data && res.data.error) ? res.data.error : "Could not save client.";
                            cliErrBox.classList.remove("qt-col-hidden");
                        }
                        return;
                    }
                    var cl = res.data.client;
                    var accGroup = document.getElementById("qt-acc-client-optgroup");
                    if (qtUnifiedSel && accGroup && cl) {
                        var newOpt = document.createElement("option");
                        newOpt.value = cl.value;
                        newOpt.textContent = (cl.company ? (cl.company + " — " + cl.name) : cl.name) + (cl.phone ? (" (" + cl.phone + ")") : "");
                        newOpt.setAttribute("data-source-type", "Accounts Client");
                        newOpt.setAttribute("data-id", String(cl.id));
                        newOpt.setAttribute("data-name", cl.name || "");
                        newOpt.setAttribute("data-company", cl.company || "");
                        newOpt.setAttribute("data-gstin", cl.gstin || "");
                        newOpt.setAttribute("data-pan", cl.pan || "");
                        newOpt.setAttribute("data-address", cl.address || "");
                        newOpt.setAttribute("data-city", cl.city || "");
                        newOpt.setAttribute("data-state", cl.state || "");
                        newOpt.setAttribute("data-pincode", cl.pincode || "");
                        newOpt.setAttribute("data-phone", cl.phone || "");
                        newOpt.setAttribute("data-email", cl.email || "");
                        accGroup.appendChild(newOpt);
                        qtUnifiedSel.value = cl.value;
                        applyUnifiedSelectionToHiddenFields();
                    }
                    ["qt-cli-company", "qt-cli-name", "qt-cli-phone", "qt-cli-email", "qt-cli-gstin", "qt-cli-pan", "qt-cli-state", "qt-cli-address", "qt-cli-city", "qt-cli-pincode"].forEach(function (fid) {
                        var el = document.getElementById(fid);
                        if (el) el.value = "";
                    });
                    updateClientPreviewCard(true);
                    closeClientModal();
                })
                .catch(function () {
                    cliSaveBtn.disabled = false;
                    if (cliErrBox) {
                        cliErrBox.textContent = "Network error while saving client.";
                        cliErrBox.classList.remove("qt-col-hidden");
                    }
                });
        });
    }
    if (clearClientBtn) {
        clearClientBtn.addEventListener("click", function () {
            if (qtUnifiedSel) qtUnifiedSel.value = "";
            applyUnifiedSelectionToHiddenFields();
            updateClientPreviewCard(false);
        });
    }

    // 5. Shipping & Transport Details Toggle + Sync
    var chkShipping = document.getElementById("qt-chk-shipping");
    var shippingPanel = document.getElementById("qt-shipping-panel");
    function syncShippingState() {
        saveStudioConfig(function (c) {
            c.shipping = {
                enabled: !!(chkShipping && chkShipping.checked),
                ship_to_name: ((document.getElementById("qt-ship-name") || {}).value || "").trim(),
                city: ((document.getElementById("qt-ship-city") || {}).value || "").trim(),
                state: ((document.getElementById("qt-ship-state") || {}).value || "").trim(),
                address: ((document.getElementById("qt-ship-addr") || {}).value || "").trim(),
            };
        });
    }
    if (chkShipping && shippingPanel) {
        chkShipping.addEventListener("change", function () {
            shippingPanel.classList.toggle("is-open", chkShipping.checked);
            syncShippingState();
        });
        ["qt-ship-name", "qt-ship-city", "qt-ship-state", "qt-ship-addr"].forEach(function (id) {
            var el = document.getElementById(id);
            if (el) el.addEventListener("input", syncShippingState);
        });
    }

    // 6. Bank & UPI DB-backed Payment Account Cards & Modals
    var bankEmpty = document.getElementById("qt-bank-empty");
    var bankActive = document.getElementById("qt-bank-active");
    var bankToggle = document.getElementById("qt-bank-toggle");
    var bankInner = document.getElementById("qt-bank-inner");
    var bankSelect = document.getElementById("qt-bank-select");
    var bankModal = document.getElementById("qt-bank-modal-backdrop");
    var bankModalTitle = document.getElementById("qt-bank-modal-title");
    var bankErr = document.getElementById("qt-bank-error");
    var bankEditId = document.getElementById("qt-bank-edit-id");
    var bankNameInp = document.getElementById("qt-bank-name");
    var bankAccInp = document.getElementById("qt-bank-acc");
    var bankIfscInp = document.getElementById("qt-bank-ifsc");
    var bankBranchInp = document.getElementById("qt-bank-branch");
    var bankBenInp = document.getElementById("qt-bank-ben");
    var bankTypeSel = document.getElementById("qt-bank-type");
    var bankDefChk = document.getElementById("qt-bank-default-chk");

    function applyBankDisplayFromObj(bObj, showFlag) {
        var dispBen = document.getElementById("qt-bank-disp-ben");
        var dispType = document.getElementById("qt-bank-disp-type");
        var dispMeta = document.getElementById("qt-bank-disp-meta");
        var bn = (bObj.bank_name || "").trim();
        var ba = (bObj.account_no || bObj.account_number || "").trim();
        var bi = (bObj.ifsc || bObj.ifsc_code || "").trim();
        var bbr = (bObj.branch || "").trim();
        var bben = (bObj.beneficiary || bObj.beneficiary_name || "").trim();
        var bty = (bObj.account_type || "Current").trim();
        if (dispBen) dispBen.textContent = bben || "Account Holder";
        if (dispType) dispType.textContent = bty;
        if (dispMeta) {
            dispMeta.textContent = "Bank: " + (bn || "Not configured") +
                (bbr ? (" (" + bbr + ")") : "") +
                (ba ? (" · A/C No: " + ba) : "") +
                (bi ? (" · IFSC: " + bi) : "");
        }
        saveStudioConfig(function (c) {
            c.bank = {
                acc_bank_account_id: bObj.id ? Number(bObj.id) : null,
                show: typeof showFlag === "boolean" ? showFlag : !!(bankToggle && bankToggle.checked),
                bank_name: bn,
                account_no: ba,
                ifsc: bi,
                branch: bbr,
                beneficiary: bben,
                account_type: bty,
            };
        });
    }

    var bankDelBtn = document.getElementById("qt-bank-modal-delete");

    function renderBankSelectOptions(list, selectedId) {
        if (!bankSelect) return;
        bankSelect.innerHTML = "";
        (list || []).forEach(function (item) {
            var op = document.createElement("option");
            op.value = String(item.id);
            op.setAttribute("data-bank-name", item.bank_name || "");
            op.setAttribute("data-account-number", item.account_number || "");
            op.setAttribute("data-ifsc", item.ifsc_code || "");
            op.setAttribute("data-branch", item.branch || "");
            op.setAttribute("data-beneficiary", item.beneficiary_name || "");
            op.setAttribute("data-account-type", item.account_type || "Current");
            var tail = (item.account_number && item.account_number.length >= 4) ? (" (••" + item.account_number.slice(-4) + ")") : "";
            op.textContent = (item.bank_name || "Bank") + tail + (item.is_default ? " — Default" : "");
            if (selectedId && item.id === selectedId) op.selected = true;
            bankSelect.appendChild(op);
        });
    }

    function openBankModal(isEdit) {
        if (!bankModal) return;
        if (bankErr) { bankErr.textContent = ""; bankErr.classList.add("qt-col-hidden"); }
        var cur = (getTaxConfig().bank) || {};
        if (isEdit && (cur.bank_name || cur.account_no)) {
            if (bankModalTitle) bankModalTitle.textContent = "Edit Bank Account";
            if (bankEditId) bankEditId.value = cur.acc_bank_account_id ? String(cur.acc_bank_account_id) : "";
            if (bankNameInp) bankNameInp.value = cur.bank_name || "";
            if (bankAccInp) bankAccInp.value = cur.account_no || "";
            if (bankIfscInp) bankIfscInp.value = cur.ifsc || "";
            if (bankBranchInp) bankBranchInp.value = cur.branch || "";
            if (bankBenInp) bankBenInp.value = cur.beneficiary || "";
            if (bankTypeSel) bankTypeSel.value = cur.account_type || "Current";
            if (bankDelBtn) bankDelBtn.classList.toggle("qt-col-hidden", !cur.acc_bank_account_id);
        } else {
            if (bankModalTitle) bankModalTitle.textContent = "Add Bank Account";
            if (bankEditId) bankEditId.value = "";
            if (bankNameInp) bankNameInp.value = "";
            if (bankAccInp) bankAccInp.value = "";
            if (bankIfscInp) bankIfscInp.value = "";
            if (bankBranchInp) bankBranchInp.value = "";
            if (bankBenInp) bankBenInp.value = "";
            if (bankTypeSel) bankTypeSel.value = "Current";
            if (bankDelBtn) bankDelBtn.classList.add("qt-col-hidden");
        }
        if (bankDefChk) bankDefChk.checked = true;
        bankModal.classList.add("is-open");
    }

    if (bankToggle && bankInner) {
        bankToggle.addEventListener("change", function () {
            bankInner.classList.toggle("qt-col-hidden", !bankToggle.checked);
            var cur = (getTaxConfig().bank) || {};
            saveStudioConfig(function (c) {
                c.bank = Object.assign({}, cur, { show: !!bankToggle.checked });
            });
        });
    }
    if (bankSelect) {
        bankSelect.addEventListener("change", function () {
            var opt = bankSelect.options[bankSelect.selectedIndex];
            if (!opt) return;
            applyBankDisplayFromObj({
                id: opt.value || null,
                bank_name: opt.getAttribute("data-bank-name") || "",
                account_number: opt.getAttribute("data-account-number") || "",
                ifsc_code: opt.getAttribute("data-ifsc") || "",
                branch: opt.getAttribute("data-branch") || "",
                beneficiary_name: opt.getAttribute("data-beneficiary") || "",
                account_type: opt.getAttribute("data-account-type") || "Current",
            }, true);
            if (bankToggle) bankToggle.checked = true;
            if (bankInner) bankInner.classList.remove("qt-col-hidden");
        });
    }
    ["qt-btn-open-bank-modal", "qt-btn-add-bank-new"].forEach(function (id) {
        var btn = document.getElementById(id);
        if (btn) btn.addEventListener("click", function () { openBankModal(false); });
    });
    var bankEditBtn = document.getElementById("qt-btn-edit-bank");
    if (bankEditBtn) bankEditBtn.addEventListener("click", function () { openBankModal(true); });
    ["qt-bank-modal-close", "qt-bank-modal-cancel"].forEach(function (id) {
        var b = document.getElementById(id);
        if (b && bankModal) b.addEventListener("click", function () { bankModal.classList.remove("is-open"); });
    });
    if (bankModal) {
        bankModal.addEventListener("click", function (ev) {
            if (ev.target === bankModal) bankModal.classList.remove("is-open");
        });
    }
    var bankSaveBtn = document.getElementById("qt-bank-modal-save");
    if (bankSaveBtn && bankModal) {
        bankSaveBtn.addEventListener("click", function () {
            var bn = (bankNameInp ? bankNameInp.value : "").trim();
            var ba = (bankAccInp ? bankAccInp.value : "").trim();
            if (!bn || !ba) {
                if (bankErr) { bankErr.textContent = "Bank Name and Account Number are required."; bankErr.classList.remove("qt-col-hidden"); }
                return;
            }
            bankSaveBtn.disabled = true;
            fetch(bankModal.getAttribute("data-save-url"), {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": bankModal.getAttribute("data-csrf") || "",
                },
                body: JSON.stringify({
                    id: bankEditId ? bankEditId.value : "",
                    bank_name: bn,
                    account_number: ba,
                    ifsc_code: bankIfscInp ? bankIfscInp.value.trim() : "",
                    branch: bankBranchInp ? bankBranchInp.value.trim() : "",
                    beneficiary_name: bankBenInp ? bankBenInp.value.trim() : "",
                    account_type: bankTypeSel ? bankTypeSel.value : "Current",
                    is_default: !!(bankDefChk && bankDefChk.checked),
                }),
            }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
              .then(function (res) {
                  bankSaveBtn.disabled = false;
                  if (!res.ok || !res.data || !res.data.success) {
                      if (bankErr) { bankErr.textContent = (res.data && res.data.error) || "Could not save bank account."; bankErr.classList.remove("qt-col-hidden"); }
                      return;
                  }
                  var saved = res.data.bank_account;
                  renderBankSelectOptions(res.data.bank_accounts, saved.id);
                  if (bankEmpty) bankEmpty.classList.add("qt-col-hidden");
                  if (bankActive) bankActive.classList.remove("qt-col-hidden");
                  if (bankToggle) bankToggle.checked = true;
                  if (bankInner) bankInner.classList.remove("qt-col-hidden");
                  applyBankDisplayFromObj(saved, true);
                  bankModal.classList.remove("is-open");
              }).catch(function () {
                  bankSaveBtn.disabled = false;
                  if (bankErr) { bankErr.textContent = "Network error while saving bank account."; bankErr.classList.remove("qt-col-hidden"); }
              });
        });
    }
    if (bankDelBtn && bankModal) {
        bankDelBtn.addEventListener("click", function () {
            var delId = (bankEditId ? bankEditId.value : "").trim();
            if (!delId) return;
            bankDelBtn.disabled = true;
            fetch("/quotations/api/bank-accounts/" + encodeURIComponent(delId) + "/delete", {
                method: "POST",
                headers: { "X-CSRFToken": bankModal.getAttribute("data-csrf") || "" },
            }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
              .then(function (res) {
                  bankDelBtn.disabled = false;
                  if (!res.ok || !res.data || !res.data.success) {
                      if (bankErr) { bankErr.textContent = (res.data && res.data.error) || "Could not remove bank account."; bankErr.classList.remove("qt-col-hidden"); }
                      return;
                  }
                  var rem = res.data.bank_accounts || [];
                  if (rem.length) {
                      renderBankSelectOptions(rem, rem[0].id);
                      applyBankDisplayFromObj(rem[0], true);
                  } else {
                      renderBankSelectOptions([], null);
                      applyBankDisplayFromObj({}, false);
                      if (bankToggle) bankToggle.checked = false;
                      if (bankActive) bankActive.classList.add("qt-col-hidden");
                      if (bankEmpty) bankEmpty.classList.remove("qt-col-hidden");
                  }
                  bankModal.classList.remove("is-open");
              }).catch(function () {
                  bankDelBtn.disabled = false;
              });
        });
    }

    var upiEmpty = document.getElementById("qt-upi-empty");
    var upiActive = document.getElementById("qt-upi-active");
    var upiToggle = document.getElementById("qt-upi-toggle");
    var upiInner = document.getElementById("qt-upi-inner");
    var upiAnyAmt = document.getElementById("qt-upi-any-amt");
    var upiSelect = document.getElementById("qt-upi-select");
    var upiModal = document.getElementById("qt-upi-modal-backdrop");
    var upiModalTitle = document.getElementById("qt-upi-modal-title");
    var upiErr = document.getElementById("qt-upi-error");
    var upiEditId = document.getElementById("qt-upi-edit-id");
    var upiIdInp = document.getElementById("qt-upi-id-inp");
    var upiLabelInp = document.getElementById("qt-upi-label-inp");
    var upiModalAnyAmt = document.getElementById("qt-upi-modal-any-amt");
    var upiDefChk = document.getElementById("qt-upi-default-chk");

    function applyUpiDisplayFromObj(uObj, showFlag) {
        var dispId = document.getElementById("qt-upi-disp-id");
        var dispLbl = document.getElementById("qt-upi-disp-label");
        var uid = (uObj.upi_id || "").trim();
        var ulbl = (uObj.label || "").trim();
        var anyAmt = typeof uObj.let_pay_any_amount === "boolean" ? uObj.let_pay_any_amount : !!(upiAnyAmt && upiAnyAmt.checked);
        var existingQr = ((getTaxConfig().upi) || {}).qr_image_path || "";
        if (dispId) dispId.textContent = uid || "Not set — click Add UPI ID";
        if (dispLbl) dispLbl.textContent = ulbl;
        if (upiAnyAmt) upiAnyAmt.checked = anyAmt;
        saveStudioConfig(function (c) {
            c.upi = {
                acc_upi_account_id: uObj.id ? Number(uObj.id) : null,
                show: typeof showFlag === "boolean" ? showFlag : !!(upiToggle && upiToggle.checked),
                upi_id: uid,
                label: ulbl,
                let_pay_any_amount: anyAmt,
                qr_image_path: existingQr,
            };
        });
    }

    var upiQrInp = document.getElementById("qt-upi-qr-inp");
    var upiQrPreview = document.getElementById("qt-upi-qr-preview");
    var upiQrPlaceholder = document.getElementById("qt-upi-qr-placeholder");
    var upiQrRemoveBtn = document.getElementById("qt-upi-qr-remove");
    var upiQrHint = document.getElementById("qt-upi-qr-hint");
    var upiUploadEmptyBtn = document.getElementById("qt-btn-upload-scanner-empty");

    if (upiUploadEmptyBtn && upiQrInp) {
        upiUploadEmptyBtn.addEventListener("click", function () {
            if (upiEmpty) upiEmpty.classList.add("qt-col-hidden");
            if (upiActive) upiActive.classList.remove("qt-col-hidden");
            if (upiToggle) upiToggle.checked = true;
            if (upiInner) upiInner.classList.remove("qt-col-hidden");
            var cur = (getTaxConfig().upi) || {};
            saveStudioConfig(function (c) {
                c.upi = Object.assign({}, cur, { show: true });
            });
            upiQrInp.click();
        });
    }
    if (upiQrInp && upiQrPreview) {
        upiQrInp.addEventListener("change", function () {
            var f = upiQrInp.files && upiQrInp.files[0];
            if (!f || !f.type || f.type.indexOf("image/") !== 0) return;
            upiQrPreview.src = URL.createObjectURL(f);
            upiQrPreview.classList.remove("qt-col-hidden");
            if (upiQrPlaceholder) upiQrPlaceholder.classList.add("qt-col-hidden");
            if (upiQrRemoveBtn) upiQrRemoveBtn.classList.remove("qt-col-hidden");
            if (upiQrHint) upiQrHint.textContent = "Custom scanner selected — will render in Quotation PDF.";
            if (upiEmpty) upiEmpty.classList.add("qt-col-hidden");
            if (upiActive) upiActive.classList.remove("qt-col-hidden");
            if (upiToggle) upiToggle.checked = true;
            if (upiInner) upiInner.classList.remove("qt-col-hidden");
            var cur = (getTaxConfig().upi) || {};
            saveStudioConfig(function (c) {
                c.upi = Object.assign({}, cur, { show: true });
            });
        });
    }
    if (upiQrRemoveBtn) {
        upiQrRemoveBtn.addEventListener("click", function () {
            if (upiQrInp) upiQrInp.value = "";
            if (upiQrPreview) {
                upiQrPreview.src = "";
                upiQrPreview.classList.add("qt-col-hidden");
            }
            if (upiQrPlaceholder) upiQrPlaceholder.classList.remove("qt-col-hidden");
            upiQrRemoveBtn.classList.add("qt-col-hidden");
            if (upiQrHint) upiQrHint.textContent = "Upload your GPay / PhonePe / PayTM scanner image (optional).";
            var cur = (getTaxConfig().upi) || {};
            saveStudioConfig(function (c) {
                c.upi = Object.assign({}, cur, { qr_image_path: "" });
            });
        });
    }

    var upiDelBtn = document.getElementById("qt-upi-modal-delete");

    function renderUpiSelectOptions(list, selectedId) {
        if (!upiSelect) return;
        upiSelect.innerHTML = "";
        (list || []).forEach(function (item) {
            var op = document.createElement("option");
            op.value = String(item.id);
            op.setAttribute("data-upi-id", item.upi_id || "");
            op.setAttribute("data-label", item.label || "");
            op.setAttribute("data-any-amt", item.let_pay_any_amount ? "1" : "0");
            op.textContent = item.upi_id + (item.label ? (" (" + item.label + ")") : "") + (item.is_default ? " — Default" : "");
            if (selectedId && item.id === selectedId) op.selected = true;
            upiSelect.appendChild(op);
        });
    }

    function openUpiModal(isEdit) {
        if (!upiModal) return;
        if (upiErr) { upiErr.textContent = ""; upiErr.classList.add("qt-col-hidden"); }
        var cur = (getTaxConfig().upi) || {};
        if (isEdit && cur.upi_id) {
            if (upiModalTitle) upiModalTitle.textContent = "Edit UPI Details";
            if (upiEditId) upiEditId.value = cur.acc_upi_account_id ? String(cur.acc_upi_account_id) : "";
            if (upiIdInp) upiIdInp.value = cur.upi_id || "";
            if (upiLabelInp) upiLabelInp.value = cur.label || "";
            if (upiModalAnyAmt) upiModalAnyAmt.checked = cur.let_pay_any_amount !== false;
            if (upiDelBtn) upiDelBtn.classList.toggle("qt-col-hidden", !cur.acc_upi_account_id);
        } else {
            if (upiModalTitle) upiModalTitle.textContent = "Add UPI ID";
            if (upiEditId) upiEditId.value = "";
            if (upiIdInp) upiIdInp.value = "";
            if (upiLabelInp) upiLabelInp.value = "";
            if (upiModalAnyAmt) upiModalAnyAmt.checked = true;
            if (upiDelBtn) upiDelBtn.classList.add("qt-col-hidden");
        }
        if (upiDefChk) upiDefChk.checked = true;
        upiModal.classList.add("is-open");
    }

    if (upiToggle && upiInner) {
        upiToggle.addEventListener("change", function () {
            upiInner.classList.toggle("qt-col-hidden", !upiToggle.checked);
            var cur = (getTaxConfig().upi) || {};
            saveStudioConfig(function (c) {
                c.upi = Object.assign({}, cur, { show: !!upiToggle.checked });
            });
        });
    }
    if (upiAnyAmt) {
        upiAnyAmt.addEventListener("change", function () {
            var cur = (getTaxConfig().upi) || {};
            saveStudioConfig(function (c) {
                c.upi = Object.assign({}, cur, { let_pay_any_amount: !!upiAnyAmt.checked });
            });
        });
    }
    if (upiSelect) {
        upiSelect.addEventListener("change", function () {
            var opt = upiSelect.options[upiSelect.selectedIndex];
            if (!opt) return;
            applyUpiDisplayFromObj({
                id: opt.value || null,
                upi_id: opt.getAttribute("data-upi-id") || "",
                label: opt.getAttribute("data-label") || "",
                let_pay_any_amount: opt.getAttribute("data-any-amt") !== "0",
            }, true);
            if (upiToggle) upiToggle.checked = true;
            if (upiInner) upiInner.classList.remove("qt-col-hidden");
        });
    }
    ["qt-btn-open-upi-modal", "qt-btn-add-upi-new"].forEach(function (id) {
        var btn = document.getElementById(id);
        if (btn) btn.addEventListener("click", function () { openUpiModal(false); });
    });
    var upiEditBtn = document.getElementById("qt-btn-edit-upi");
    if (upiEditBtn) upiEditBtn.addEventListener("click", function () { openUpiModal(true); });
    ["qt-upi-modal-close", "qt-upi-modal-cancel"].forEach(function (id) {
        var b = document.getElementById(id);
        if (b && upiModal) b.addEventListener("click", function () { upiModal.classList.remove("is-open"); });
    });
    if (upiModal) {
        upiModal.addEventListener("click", function (ev) {
            if (ev.target === upiModal) upiModal.classList.remove("is-open");
        });
    }
    var upiSaveBtn = document.getElementById("qt-upi-modal-save");
    if (upiSaveBtn && upiModal) {
        upiSaveBtn.addEventListener("click", function () {
            var uid = (upiIdInp ? upiIdInp.value : "").trim();
            if (!uid || uid.indexOf("@") === -1) {
                if (upiErr) { upiErr.textContent = "Please enter a valid UPI ID (e.g. business@okicici)."; upiErr.classList.remove("qt-col-hidden"); }
                return;
            }
            upiSaveBtn.disabled = true;
            fetch(upiModal.getAttribute("data-save-url"), {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": upiModal.getAttribute("data-csrf") || "",
                },
                body: JSON.stringify({
                    id: upiEditId ? upiEditId.value : "",
                    upi_id: uid,
                    label: upiLabelInp ? upiLabelInp.value.trim() : "",
                    let_pay_any_amount: !!(upiModalAnyAmt && upiModalAnyAmt.checked),
                    is_default: !!(upiDefChk && upiDefChk.checked),
                }),
            }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
              .then(function (res) {
                  upiSaveBtn.disabled = false;
                  if (!res.ok || !res.data || !res.data.success) {
                      if (upiErr) { upiErr.textContent = (res.data && res.data.error) || "Could not save UPI ID."; upiErr.classList.remove("qt-col-hidden"); }
                      return;
                  }
                  var saved = res.data.upi_account;
                  renderUpiSelectOptions(res.data.upi_accounts, saved.id);
                  if (upiEmpty) upiEmpty.classList.add("qt-col-hidden");
                  if (upiActive) upiActive.classList.remove("qt-col-hidden");
                  if (upiToggle) upiToggle.checked = true;
                  if (upiInner) upiInner.classList.remove("qt-col-hidden");
                  applyUpiDisplayFromObj(saved, true);
                  upiModal.classList.remove("is-open");
              }).catch(function () {
                  upiSaveBtn.disabled = false;
                  if (upiErr) { upiErr.textContent = "Network error while saving UPI ID."; upiErr.classList.remove("qt-col-hidden"); }
              });
        });
    }
    if (upiDelBtn && upiModal) {
        upiDelBtn.addEventListener("click", function () {
            var delId = (upiEditId ? upiEditId.value : "").trim();
            if (!delId) return;
            upiDelBtn.disabled = true;
            fetch("/quotations/api/upi-accounts/" + encodeURIComponent(delId) + "/delete", {
                method: "POST",
                headers: { "X-CSRFToken": upiModal.getAttribute("data-csrf") || "" },
            }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
              .then(function (res) {
                  upiDelBtn.disabled = false;
                  if (!res.ok || !res.data || !res.data.success) {
                      if (upiErr) { upiErr.textContent = (res.data && res.data.error) || "Could not remove UPI ID."; upiErr.classList.remove("qt-col-hidden"); }
                      return;
                  }
                  var rem = res.data.upi_accounts || [];
                  if (rem.length) {
                      renderUpiSelectOptions(rem, rem[0].id);
                      applyUpiDisplayFromObj(rem[0], true);
                  } else {
                      renderUpiSelectOptions([], null);
                      applyUpiDisplayFromObj({}, false);
                      if (upiToggle) upiToggle.checked = false;
                      if (upiActive) upiActive.classList.add("qt-col-hidden");
                      if (upiEmpty) upiEmpty.classList.remove("qt-col-hidden");
                  }
                  upiModal.classList.remove("is-open");
              }).catch(function () {
                  upiDelBtn.disabled = false;
              });
        });
    }

    // 7. Summary & Total in Words Visibility Toggles
    var sumVisBtn = document.getElementById("qt-sum-toggle-vis");
    var sumVisLbl = document.getElementById("qt-sum-toggle-lbl");
    var sumVisStatus = document.getElementById("qt-sum-vis-status");
    if (sumVisBtn && sumVisStatus) {
        sumVisBtn.addEventListener("click", function () {
            var cur = getTaxConfig().summary_visible !== false;
            var next = !cur;
            sumVisStatus.textContent = next ? "Visible in Quotation" : "Hidden in Quotation";
            if (sumVisLbl) sumVisLbl.textContent = next ? "Hide" : "Show";
            else sumVisBtn.textContent = next ? "Hide" : "Show";
            saveStudioConfig(function (c) { c.summary_visible = next; });
        });
    }
    var wordsVisBtn = document.getElementById("qt-words-toggle-vis");
    var wordsVisLbl = document.getElementById("qt-words-toggle-lbl");
    var wordsVisStatus = document.getElementById("qt-words-vis-status");
    if (wordsVisBtn && wordsVisStatus) {
        wordsVisBtn.addEventListener("click", function () {
            var cur = getTaxConfig().words_visible !== false;
            var next = !cur;
            wordsVisStatus.textContent = next ? "Visible in Quotation" : "Hidden in Quotation";
            if (wordsVisLbl) wordsVisLbl.textContent = next ? "Hide" : "Show";
            else wordsVisBtn.textContent = next ? "Hide" : "Show";
            saveStudioConfig(function (c) { c.words_visible = next; });
        });
    }

    // 8. Modular Section Toggle Pills + Converted DB-backed Terms & Conditions Editor
    var termsListEl = document.getElementById("qt-terms-list");
    var termsActiveInp = document.getElementById("qt-acc-terms-active");

    function renumberAndSyncTerms() {
        if (!termsListEl) return;
        var num = 0;
        var activeGrp = "";
        Array.from(termsListEl.children).forEach(function (child) {
            if (child.hasAttribute("data-qt-term-group")) {
                var gInp = child.querySelector(".qt-term-group-inp");
                activeGrp = gInp ? gInp.value.trim() : "";
            } else if (child.hasAttribute("data-qt-term-row")) {
                num += 1;
                var numSpan = child.querySelector(".qt-term-num");
                if (numSpan) numSpan.textContent = num < 10 ? ("0" + num) : String(num);
                var gHid = child.querySelector(".qt-term-group-val");
                if (gHid) gHid.value = activeGrp;
            }
        });
        var rows = Array.from(termsListEl.querySelectorAll("[data-qt-term-row]"));
        rows.forEach(function (r, idx) {
            var upBtn = r.querySelector(".qt-term-up");
            var dnBtn = r.querySelector(".qt-term-down");
            if (upBtn) upBtn.classList.toggle("qt-col-hidden", idx === 0);
            if (dnBtn) dnBtn.classList.toggle("qt-col-hidden", idx === rows.length - 1);
        });
    }

    function createTermRowEl(textVal, focusIt) {
        var row = document.createElement("div");
        row.className = "qt-term-row";
        row.setAttribute("data-qt-term-row", "1");

        var gHid = document.createElement("input");
        gHid.type = "hidden";
        gHid.name = "acc_term_group[]";
        gHid.className = "qt-term-group-val";
        gHid.value = "";
        row.appendChild(gHid);

        var numSpan = document.createElement("span");
        numSpan.className = "qt-term-num";
        numSpan.textContent = "01";
        row.appendChild(numSpan);

        var inp = document.createElement("input");
        inp.type = "text";
        inp.className = "qt-term-underline-inp";
        inp.name = "acc_term_text[]";
        inp.value = textVal || "";
        inp.placeholder = "Enter term or condition (e.g. Applicable taxes will be extra.)";
        row.appendChild(inp);

        var ctrls = document.createElement("div");
        ctrls.className = "qt-term-ctrls";
        var rm = document.createElement("button");
        rm.type = "button";
        rm.className = "qt-term-ctrl-btn qt-term-rm";
        rm.title = "Remove term";
        rm.innerHTML = "&times;";
        var dn = document.createElement("button");
        dn.type = "button";
        dn.className = "qt-term-ctrl-btn qt-term-down";
        dn.title = "Move down";
        dn.innerHTML = "&darr;";
        var up = document.createElement("button");
        up.type = "button";
        up.className = "qt-term-ctrl-btn qt-term-up";
        up.title = "Move up";
        up.innerHTML = "&uarr;";
        ctrls.appendChild(rm);
        ctrls.appendChild(dn);
        ctrls.appendChild(up);
        row.appendChild(ctrls);

        if (termsListEl) {
            termsListEl.appendChild(row);
            renumberAndSyncTerms();
            if (focusIt) inp.focus();
        }
        return row;
    }

    function createTermGroupEl(groupTitle) {
        if (!termsListEl) return null;
        var grp = document.createElement("div");
        grp.className = "qt-term-group-row";
        grp.setAttribute("data-qt-term-group", "1");

        var badge = document.createElement("span");
        badge.className = "ws-badge ws-badge--info";
        badge.textContent = "Group";
        grp.appendChild(badge);

        var gInp = document.createElement("input");
        gInp.type = "text";
        gInp.className = "qt-term-group-inp";
        gInp.value = groupTitle || "";
        gInp.placeholder = "Group title (e.g. Payment & Delivery)";
        gInp.addEventListener("input", renumberAndSyncTerms);
        grp.appendChild(gInp);

        var rm = document.createElement("button");
        rm.type = "button";
        rm.className = "qt-term-ctrl-btn";
        rm.setAttribute("data-qt-rm-term-group", "1");
        rm.title = "Remove group header";
        rm.innerHTML = "&times;";
        grp.appendChild(rm);

        termsListEl.appendChild(grp);
        renumberAndSyncTerms();
        return gInp;
    }

    if (termsListEl) {
        termsListEl.addEventListener("input", function (ev) {
            if (ev.target && ev.target.classList.contains("qt-term-group-inp")) {
                renumberAndSyncTerms();
            }
        });
        termsListEl.addEventListener("click", function (ev) {
            var rmGrpBtn = ev.target.closest("[data-qt-rm-term-group]");
            if (rmGrpBtn) {
                var grpEl = rmGrpBtn.closest("[data-qt-term-group]");
                if (grpEl) grpEl.remove();
                renumberAndSyncTerms();
                return;
            }
            var rowEl = ev.target.closest("[data-qt-term-row]");
            if (!rowEl) return;
            if (ev.target.closest(".qt-term-rm")) {
                rowEl.remove();
                renumberAndSyncTerms();
                return;
            }
            if (ev.target.closest(".qt-term-up")) {
                var rows = Array.from(termsListEl.querySelectorAll("[data-qt-term-row]"));
                var idx = rows.indexOf(rowEl);
                if (idx > 0) {
                    var prevRow = rows[idx - 1];
                    termsListEl.insertBefore(rowEl, prevRow);
                    renumberAndSyncTerms();
                }
                return;
            }
            if (ev.target.closest(".qt-term-down")) {
                var rowsD = Array.from(termsListEl.querySelectorAll("[data-qt-term-row]"));
                var idxD = rowsD.indexOf(rowEl);
                if (idxD >= 0 && idxD < rowsD.length - 1) {
                    var nextRow = rowsD[idxD + 1];
                    termsListEl.insertBefore(nextRow, rowEl);
                    renumberAndSyncTerms();
                }
            }
        });
        renumberAndSyncTerms();
    }

    var addTermBtn = document.getElementById("qt-btn-add-term");
    if (addTermBtn) {
        addTermBtn.addEventListener("click", function () {
            createTermRowEl("", true);
        });
    }
    var addTermGrpBtn = document.getElementById("qt-btn-add-term-group");
    if (addTermGrpBtn) {
        addTermGrpBtn.addEventListener("click", function () {
            var gInp = createTermGroupEl("");
            createTermRowEl("", false);
            if (gInp) gInp.focus();
        });
    }
    var saveDefaultTermsBtn = document.getElementById("qt-btn-save-default-terms");
    if (saveDefaultTermsBtn && termsListEl) {
        saveDefaultTermsBtn.addEventListener("click", function () {
            renumberAndSyncTerms();
            var items = [];
            Array.from(termsListEl.querySelectorAll("[data-qt-term-row]")).forEach(function (r) {
                var txt = ((r.querySelector(".qt-term-underline-inp") || {}).value || "").trim();
                var grp = ((r.querySelector(".qt-term-group-val") || {}).value || "").trim();
                if (txt) items.push({ group_name: grp, term_text: txt });
            });
            saveDefaultTermsBtn.disabled = true;
            fetch(termsListEl.getAttribute("data-save-defaults-url"), {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": termsListEl.getAttribute("data-csrf") || "",
                },
                body: JSON.stringify({ terms: items }),
            }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
              .then(function (res) {
                  saveDefaultTermsBtn.disabled = false;
                  var msgEl = document.getElementById("qt-terms-save-msg");
                  if (res.ok && res.data && res.data.success && msgEl) {
                      msgEl.textContent = "Saved as defaults";
                      msgEl.classList.remove("qt-col-hidden");
                      setTimeout(function () { msgEl.classList.add("qt-col-hidden"); }, 2500);
                  }
              }).catch(function () { saveDefaultTermsBtn.disabled = false; });
        });
    }

    document.querySelectorAll("[data-qt-section-btn]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            var secId = btn.getAttribute("data-qt-section-btn");
            var secEl = secId ? document.getElementById(secId) : null;
            if (!secEl) return;
            var convertMode = btn.getAttribute("data-qt-convert") === "true";
            if (convertMode) {
                secEl.classList.add("is-open");
                btn.classList.add("is-active", "qt-col-hidden");
                if (secId === "qt-sec-notes") {
                    var nEd = document.getElementById("qt-notes-editor");
                    if (nEd) setTimeout(function () { nEd.focus(); }, 20);
                } else if (secId === "qt-sec-contact") {
                    syncContactCfg();
                } else if (secId === "qt-sec-terms") {
                    if (termsActiveInp) termsActiveInp.value = "1";
                    if (termsListEl && termsListEl.querySelectorAll("[data-qt-term-row]").length === 0) {
                        var defs = [];
                        try { defs = JSON.parse(termsListEl.getAttribute("data-default-terms") || "[]") || []; } catch (_e) { defs = []; }
                        if (defs.length) {
                            var lastG = "";
                            defs.forEach(function (d) {
                                var dg = (d.group_name || "").trim();
                                if (dg && dg !== lastG) { createTermGroupEl(dg); lastG = dg; }
                                createTermRowEl(d.term_text || "", false);
                            });
                        } else {
                            createTermRowEl("", true);
                        }
                    }
                }
            } else {
                var nowOpen = !secEl.classList.contains("is-open");
                secEl.classList.toggle("is-open", nowOpen);
                btn.classList.toggle("is-active", nowOpen);
            }
        });
    });
    document.querySelectorAll("[data-qt-close-section]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            var secId = btn.getAttribute("data-qt-close-section");
            var secEl = secId ? document.getElementById(secId) : null;
            if (secEl) secEl.classList.remove("is-open");
            var pill = document.querySelector('[data-qt-section-btn="' + secId + '"]');
            if (pill) {
                pill.classList.remove("is-active");
                pill.classList.remove("qt-col-hidden");
            }
            if (secId === "qt-sec-terms" && termsActiveInp) {
                termsActiveInp.value = "0";
            } else if (secId === "qt-sec-contact") {
                syncContactCfg();
            }
        });
    });

    // 8b. Additional Notes Rich-Text Editor & Live Counter
    var notesEditor = document.getElementById("qt-notes-editor");
    var notesTextarea = document.getElementById("notes");
    var notesCounter = document.getElementById("qt-notes-char-count");
    var notesLinkBtn = document.getElementById("qt-notes-link-btn");
    var notesLinkBar = document.getElementById("qt-notes-link-bar");
    var notesLinkUrl = document.getElementById("qt-notes-link-url");
    var notesLinkApply = document.getElementById("qt-notes-link-apply");
    var notesLinkCancel = document.getElementById("qt-notes-link-cancel");
    var NOTES_MAX_CHARS = 10000;
    var savedNotesRange = null;

    function getNotesPlainLen() {
        if (!notesEditor) return 0;
        return (notesEditor.innerText || notesEditor.textContent || "").replace(/\n$/g, "").length;
    }

    function syncNotesField() {
        if (!notesEditor) return;
        var plain = getNotesPlainLen();
        if (notesCounter) {
            notesCounter.textContent = plain + " / " + NOTES_MAX_CHARS;
        }
        if (notesTextarea) {
            var hasContent = plain.length > 0 || notesEditor.querySelector("hr") !== null;
            notesTextarea.value = hasContent ? notesEditor.innerHTML.trim() : "";
        }
    }

    function updateNotesToolbarState() {
        if (!notesEditor) return;
        document.querySelectorAll("[data-qt-note-cmd]").forEach(function (tb) {
            var cmd = tb.getAttribute("data-qt-note-cmd");
            var active = false;
            try {
                if (cmd === "blockquote") {
                    active = (document.queryCommandValue("formatBlock") || "").toLowerCase().indexOf("blockquote") !== -1;
                } else if (cmd !== "insertHorizontalRule") {
                    active = document.queryCommandState(cmd);
                }
            } catch (_e) {
                active = false;
            }
            tb.classList.toggle("is-active", !!active);
        });
    }

    if (notesEditor) {
        syncNotesField();
        notesEditor.addEventListener("input", function () {
            if (getNotesPlainLen() > NOTES_MAX_CHARS) {
                var txt = (notesEditor.innerText || "").slice(0, NOTES_MAX_CHARS);
                notesEditor.textContent = txt;
            }
            syncNotesField();
            updateNotesToolbarState();
        });
        notesEditor.addEventListener("keyup", updateNotesToolbarState);
        notesEditor.addEventListener("mouseup", updateNotesToolbarState);

        document.querySelectorAll("[data-qt-note-cmd]").forEach(function (tb) {
            tb.addEventListener("mousedown", function (ev) {
                ev.preventDefault();
            });
            tb.addEventListener("click", function () {
                var cmd = tb.getAttribute("data-qt-note-cmd");
                notesEditor.focus();
                if (cmd === "blockquote") {
                    var curBlock = (document.queryCommandValue("formatBlock") || "").toLowerCase();
                    document.execCommand("formatBlock", false, curBlock.indexOf("blockquote") !== -1 ? "p" : "blockquote");
                } else {
                    document.execCommand(cmd, false, null);
                }
                syncNotesField();
                updateNotesToolbarState();
            });
        });

        if (notesLinkBtn && notesLinkBar && notesLinkUrl) {
            notesLinkBtn.addEventListener("mousedown", function (ev) {
                ev.preventDefault();
                var sel = window.getSelection();
                if (sel && sel.rangeCount > 0 && notesEditor.contains(sel.anchorNode)) {
                    savedNotesRange = sel.getRangeAt(0).cloneRange();
                }
            });
            notesLinkBtn.addEventListener("click", function () {
                notesLinkBar.classList.toggle("qt-col-hidden");
                if (!notesLinkBar.classList.contains("qt-col-hidden")) {
                    notesLinkUrl.value = "https://";
                    notesLinkUrl.focus();
                }
            });
            if (notesLinkCancel) {
                notesLinkCancel.addEventListener("click", function () {
                    notesLinkBar.classList.add("qt-col-hidden");
                    notesEditor.focus();
                });
            }
            if (notesLinkApply) {
                notesLinkApply.addEventListener("click", function () {
                    var rawUrl = (notesLinkUrl.value || "").trim();
                    if (!rawUrl || /^javascript:/i.test(rawUrl) || /^data:/i.test(rawUrl)) {
                        notesLinkBar.classList.add("qt-col-hidden");
                        return;
                    }
                    if (!/^https?:\/\//i.test(rawUrl) && !/^mailto:/i.test(rawUrl)) {
                        rawUrl = "https://" + rawUrl.replace(/^\/+/, "");
                    }
                    notesEditor.focus();
                    if (savedNotesRange) {
                        var sel = window.getSelection();
                        sel.removeAllRanges();
                        sel.addRange(savedNotesRange);
                    }
                    document.execCommand("createLink", false, rawUrl);
                    notesLinkBar.classList.add("qt-col-hidden");
                    syncNotesField();
                    updateNotesToolbarState();
                });
            }
        }

        if (docForm) {
            docForm.addEventListener("submit", function () {
                syncNotesField();
            });
        }
    }

    // 9. Your Contact Details & Advanced Options
    var contactCard = document.getElementById("qt-sec-contact");
    var contactPrefix = document.getElementById("qt-contact-prefix");
    var contactEmail = document.getElementById("qt-contact-email");
    var contactDial = document.getElementById("qt-contact-dial");
    var contactPhone = document.getElementById("qt-contact-phone");
    function buildFullContactPhone() {
        var num = contactPhone ? contactPhone.value.trim() : "";
        var dial = contactDial ? contactDial.value.trim() : "+91";
        if (!num) return "";
        if (num.charAt(0) === "+") return num;
        return dial ? (dial + " " + num) : num;
    }
    function syncContactCfg() {
        saveStudioConfig(function (c) {
            c.contact = {
                show: !!(contactCard && contactCard.classList.contains("is-open")),
                prefix: (contactPrefix && contactPrefix.value.trim()) || "For any enquiry, reach out via",
                dial_code: (contactDial && contactDial.value.trim()) || "+91",
                email: contactEmail ? contactEmail.value.trim() : "",
                phone: buildFullContactPhone(),
            };
        });
    }
    if (contactPrefix) contactPrefix.addEventListener("input", syncContactCfg);
    if (contactEmail) contactEmail.addEventListener("input", syncContactCfg);
    if (contactDial) contactDial.addEventListener("change", syncContactCfg);
    if (contactPhone) contactPhone.addEventListener("input", syncContactCfg);

    function syncAdvancedOptions() {
        saveStudioConfig(function (c) {
            var adv = Object.assign({}, c.advanced || {});
            document.querySelectorAll("[data-qt-adv]").forEach(function (sel) {
                adv[sel.getAttribute("data-qt-adv")] = sel.value;
            });
            document.querySelectorAll("[data-qt-adv-chk]").forEach(function (chk) {
                adv[chk.getAttribute("data-qt-adv-chk")] = !!chk.checked;
            });
            c.advanced = adv;
            var taxSlabs = document.getElementById("qt-tax-slabs");
            if (taxSlabs) {
                taxSlabs.classList.toggle("qt-col-hidden", adv.tax_summary_mode === "none");
            }
        });
    }
    syncAdvancedOptions();
    document.querySelectorAll("[data-qt-adv], [data-qt-adv-chk]").forEach(function (el) {
        el.addEventListener("change", syncAdvancedOptions);
    });

    // 10. Signature Mode, Reset, Upload & Interactive Signature Pad Canvas
    var sigCollapsedBtn = document.getElementById("qt-sig-collapsed-btn");
    var sigCard = document.getElementById("qt-sig-card");
    var sigToggleVis = document.getElementById("qt-sig-toggle-vis");
    if (sigCollapsedBtn && sigCard) {
        sigCollapsedBtn.addEventListener("click", function () {
            sigCollapsedBtn.classList.add("qt-col-hidden");
            sigCard.classList.remove("qt-col-hidden");
            saveStudioConfig(function (c) { c.signature_visible = true; });
        });
    }
    if (sigToggleVis && sigCard) {
        sigToggleVis.addEventListener("click", function () {
            sigCard.classList.add("qt-col-hidden");
            if (sigCollapsedBtn) sigCollapsedBtn.classList.remove("qt-col-hidden");
            saveStudioConfig(function (c) { c.signature_visible = false; });
        });
    }
    document.querySelectorAll('input[name="qt_sig_mode"]').forEach(function (r) {
        r.addEventListener("change", function () {
            var sigTypeInp = document.getElementById("sig_type_input");
            if (sigTypeInp) sigTypeInp.value = String(r.value || "Simple").toLowerCase();
            saveStudioConfig(function (c) { c.signature_mode = r.value; });
        });
    });

    // 11. Unsaved Draft Auto-Save & Restore Banner (Create Mode LocalStorage)
    if (docForm && docForm.getAttribute("data-draft-key")) {
        var draftKey = docForm.getAttribute("data-draft-key");
        var restoreBar = document.getElementById("qt-draft-restore-bar");
        var draftContinueBtn = document.getElementById("qt-draft-continue");
        var draftDiscardBtn = document.getElementById("qt-draft-discard");
        var trackedIds = ["quotation_title", "doc_type", "measurements", "quote_level", "notes", "terms_conditions", "payment_terms", "delivery_terms", "qt-tax-config-input"];

        try {
            var savedDraftRaw = localStorage.getItem(draftKey);
            if (savedDraftRaw) {
                var savedDraft = JSON.parse(savedDraftRaw);
                if (savedDraft && typeof savedDraft === "object") {
                    trackedIds.forEach(function (id) {
                        var el = document.getElementById(id);
                        if (el && Object.prototype.hasOwnProperty.call(savedDraft, id) && savedDraft[id]) {
                            el.value = savedDraft[id];
                        }
                    });
                    if (restoreBar) restoreBar.classList.add("is-open");
                    recalcDocTotals();
                }
            }
        } catch (_e) {}

        var draftTimer = null;
        function saveDraftDebounced() {
            if (draftTimer) clearTimeout(draftTimer);
            draftTimer = setTimeout(function () {
                var snapshot = {};
                trackedIds.forEach(function (id) {
                    var el = document.getElementById(id);
                    if (el) snapshot[id] = el.value;
                });
                try { localStorage.setItem(draftKey, JSON.stringify(snapshot)); } catch (_e) {}
            }, 500);
        }
        docForm.addEventListener("input", saveDraftDebounced);
        docForm.addEventListener("change", saveDraftDebounced);
        docForm.addEventListener("submit", function () {
            try { localStorage.removeItem(draftKey); } catch (_e) {}
        });
        if (draftContinueBtn && restoreBar) {
            draftContinueBtn.addEventListener("click", function () { restoreBar.classList.remove("is-open"); });
        }
        if (draftDiscardBtn && restoreBar) {
            draftDiscardBtn.addEventListener("click", function () {
                try { localStorage.removeItem(draftKey); } catch (_e) {}
                restoreBar.classList.remove("is-open");
                window.location.reload();
            });
        }
    }

    /* Drag & Drop Quotation Attachments */
    var qtDropzone = document.getElementById("qt-att-dropzone");
    var qtAttInput = document.getElementById("attachments");
    var qtAttGrid = document.getElementById("qt-att-preview-grid");
    var qtAttCount = document.getElementById("qt-att-file-count");
    var qtSelectedFiles = [];

    function syncQtFilesToInput() {
        if (!qtAttInput || typeof DataTransfer === "undefined") return;
        var dt = new DataTransfer();
        qtSelectedFiles.forEach(function (f) { dt.items.add(f); });
        qtAttInput.files = dt.files;
    }

    function renderQtAttPreviews() {
        if (!qtAttGrid || !qtAttCount) return;
        qtAttGrid.innerHTML = "";
        if (!qtSelectedFiles.length) {
            qtAttCount.style.display = "none";
            return;
        }
        qtSelectedFiles.forEach(function (file, idx) {
            var card = document.createElement("div");
            card.className = "exp-thumb";
            if (file.type && file.type.indexOf("image/") === 0) {
                var img = document.createElement("img");
                img.src = URL.createObjectURL(file);
                img.alt = file.name;
                card.appendChild(img);
            } else {
                var badge = document.createElement("div");
                badge.className = "exp-thumb-name";
                badge.textContent = file.name;
                card.appendChild(badge);
            }
            var rm = document.createElement("button");
            rm.type = "button";
            rm.className = "exp-thumb-remove";
            rm.textContent = "×";
            rm.addEventListener("click", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                qtSelectedFiles.splice(idx, 1);
                syncQtFilesToInput();
                renderQtAttPreviews();
            });
            card.appendChild(rm);
            qtAttGrid.appendChild(card);
        });
        qtAttCount.style.display = "block";
        qtAttCount.textContent = qtSelectedFiles.length + (qtSelectedFiles.length === 1 ? " attachment selected" : " attachments selected");
    }

    function appendQtFiles(fileList) {
        Array.from(fileList || []).forEach(function (f) {
            if (!qtSelectedFiles.some(function (x) { return x.name === f.name && x.size === f.size; })) {
                qtSelectedFiles.push(f);
            }
        });
        syncQtFilesToInput();
        renderQtAttPreviews();
    }

    if (qtDropzone && qtAttInput) {
        qtDropzone.addEventListener("dragover", function (ev) { ev.preventDefault(); qtDropzone.classList.add("is-dragover"); });
        qtDropzone.addEventListener("dragleave", function () { qtDropzone.classList.remove("is-dragover"); });
        qtDropzone.addEventListener("drop", function (ev) {
            ev.preventDefault();
            qtDropzone.classList.remove("is-dragover");
            if (ev.dataTransfer && ev.dataTransfer.files) appendQtFiles(ev.dataTransfer.files);
        });
        qtAttInput.addEventListener("change", function () { appendQtFiles(qtAttInput.files); });
    }

    document.querySelectorAll("[data-qt-del-att]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            var url = btn.getAttribute("data-qt-del-att");
            var csrf = btn.getAttribute("data-csrf") || "";
            if (!url) return;
            fetch(url, {
                method: "POST",
                credentials: "same-origin",
                headers: { "X-CSRFToken": csrf, "Content-Type": "application/json" },
                body: JSON.stringify({}),
            })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (d) {
                    if (d && d.success) {
                        var wrap = btn.closest("[data-qt-att-chip]");
                        if (wrap) wrap.remove();
                    }
                })
                .catch(function () {});
        });
    });

    var sigUploadInp = document.getElementById("sig_upload");
    var sigPreviewImg = document.getElementById("qt-sig-preview");
    var sigEmptyTxt = document.getElementById("qt-sig-empty-txt");
    var sigPadHidden = document.getElementById("pad_data");
    var sigResetHidden = document.getElementById("sig_reset_input");
    var sigResetBtn = document.getElementById("qt-sig-reset-btn");

    if (sigUploadInp && sigPreviewImg) {
        sigUploadInp.addEventListener("change", function () {
            var f = sigUploadInp.files && sigUploadInp.files[0];
            if (f && f.type && f.type.indexOf("image/") === 0) {
                sigPreviewImg.src = URL.createObjectURL(f);
                sigPreviewImg.classList.remove("qt-col-hidden");
                sigPreviewImg.style.display = "inline-block";
                if (sigEmptyTxt) {
                    sigEmptyTxt.classList.add("qt-col-hidden");
                    sigEmptyTxt.style.display = "none";
                }
                if (sigPadHidden) sigPadHidden.value = "";
                if (sigResetHidden) sigResetHidden.value = "0";
            }
        });
    }
    if (sigResetBtn) {
        sigResetBtn.addEventListener("click", function () {
            if (sigUploadInp) sigUploadInp.value = "";
            if (sigPadHidden) sigPadHidden.value = "";
            if (sigResetHidden) sigResetHidden.value = "1";
            if (sigPreviewImg) {
                sigPreviewImg.removeAttribute("src");
                sigPreviewImg.classList.add("qt-col-hidden");
                sigPreviewImg.style.display = "none";
            }
            if (sigEmptyTxt) {
                sigEmptyTxt.classList.remove("qt-col-hidden");
                sigEmptyTxt.style.display = "inline";
            }
        });
    }

    var sigPadModal = document.getElementById("qt-sigpad-modal-backdrop");
    var sigPadOpenBtn = document.getElementById("qt-btn-open-sigpad");
    var sigPadCloseBtn = document.getElementById("qt-sigpad-close");
    var sigPadCancelBtn = document.getElementById("qt-sigpad-cancel");
    var sigPadClearBtn = document.getElementById("qt-sigpad-clear");
    var sigPadApplyBtn = document.getElementById("qt-sigpad-apply");
    var sigCanvas = document.getElementById("qt-sigpad-canvas");
    var sigCtx = sigCanvas && sigCanvas.getContext ? sigCanvas.getContext("2d") : null;
    var isDrawingSig = false;

    if (sigCtx && sigCanvas) {
        sigCtx.strokeStyle = "#0f172a";
        sigCtx.lineWidth = 2.4;
        sigCtx.lineCap = "round";
        sigCtx.lineJoin = "round";

        function canvasCoords(ev) {
            var rect = sigCanvas.getBoundingClientRect();
            return {
                x: (ev.clientX - rect.left) * (sigCanvas.width / (rect.width || 1)),
                y: (ev.clientY - rect.top) * (sigCanvas.height / (rect.height || 1)),
            };
        }
        sigCanvas.addEventListener("pointerdown", function (ev) {
            isDrawingSig = true;
            var p = canvasCoords(ev);
            sigCtx.beginPath();
            sigCtx.moveTo(p.x, p.y);
            if (sigCanvas.setPointerCapture) sigCanvas.setPointerCapture(ev.pointerId);
        });
        sigCanvas.addEventListener("pointermove", function (ev) {
            if (!isDrawingSig) return;
            var p = canvasCoords(ev);
            sigCtx.lineTo(p.x, p.y);
            sigCtx.stroke();
        });
        sigCanvas.addEventListener("pointerup", function () { isDrawingSig = false; });
        sigCanvas.addEventListener("pointercancel", function () { isDrawingSig = false; });
    }
    if (sigPadOpenBtn && sigPadModal) {
        sigPadOpenBtn.addEventListener("click", function () { sigPadModal.classList.add("is-open"); });
    }
    [sigPadCloseBtn, sigPadCancelBtn].forEach(function (b) {
        if (b && sigPadModal) b.addEventListener("click", function () { sigPadModal.classList.remove("is-open"); });
    });
    if (sigPadClearBtn && sigCtx && sigCanvas) {
        sigPadClearBtn.addEventListener("click", function () { sigCtx.clearRect(0, 0, sigCanvas.width, sigCanvas.height); });
    }
    if (sigPadApplyBtn && sigCanvas && sigPadModal) {
        sigPadApplyBtn.addEventListener("click", function () {
            var dataUrl = sigCanvas.toDataURL("image/png");
            if (sigPadHidden) sigPadHidden.value = dataUrl;
            if (sigUploadInp) sigUploadInp.value = "";
            if (sigResetHidden) sigResetHidden.value = "0";
            if (sigPreviewImg) {
                sigPreviewImg.src = dataUrl;
                sigPreviewImg.classList.remove("qt-col-hidden");
                sigPreviewImg.style.display = "inline-block";
            }
            if (sigEmptyTxt) {
                sigEmptyTxt.classList.add("qt-col-hidden");
                sigEmptyTxt.style.display = "none";
            }
            var sigTypeInp = document.getElementById("sig_type_input");
            if (sigTypeInp) sigTypeInp.value = "pad";
            sigPadModal.classList.remove("is-open");
        });
    }

    /* ── Quotations List: Interactive KPI, Auto-Filter & Live Search ──── */
    var qtFilterForm = document.getElementById("qt-filter-form");
    var qtStatusSel = document.getElementById("q_status");
    var qtSearchInp = document.getElementById("q_search");
    document.querySelectorAll("[data-qt-status-card]").forEach(function (cardBtn) {
        cardBtn.addEventListener("click", function () {
            if (!qtFilterForm || !qtStatusSel) return;
            qtStatusSel.value = cardBtn.getAttribute("data-qt-status-card") || "all";
            qtFilterForm.submit();
        });
    });
    if (qtFilterForm) {
        qtFilterForm.querySelectorAll(".fin-auto-submit").forEach(function (sel) {
            sel.addEventListener("change", function () { qtFilterForm.submit(); });
        });
    }
    if (qtSearchInp) {
        qtSearchInp.addEventListener("input", function () {
            var q = (qtSearchInp.value || "").trim().toLowerCase();
            var rows = document.querySelectorAll("tr.qt-row");
            if (!rows.length) return;
            rows.forEach(function (row) {
                var hay = (row.getAttribute("data-qt-search") || row.textContent || "").toLowerCase();
                row.style.display = (!q || hay.indexOf(q) !== -1) ? "" : "none";
            });
        });
    }

    /* ── Quotation View: 1-Click Share Summary Copy ───────────────────── */
    var copySummaryBtn = document.querySelector("[data-qt-copy-summary]");
    var copyToast = document.getElementById("qt-copy-toast");
    if (copySummaryBtn) {
        copySummaryBtn.addEventListener("click", function () {
            var text = copySummaryBtn.getAttribute("data-qt-copy-summary") || "";
            if (!text) return;
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(function () {
                    if (copyToast) {
                        copyToast.classList.add("is-visible");
                        setTimeout(function () { copyToast.classList.remove("is-visible"); }, 2200);
                    }
                });
            }
        });
    }

    /* ── Expenses List: Interactive KPI Filter, Auto-Filter, Live Search & 3-Dot Menu ── */
    var expFilterForm = document.getElementById("exp-filter-form");
    var expStatusSelect = document.getElementById("exp_st");
    var expMemberSelect = document.getElementById("exp_member");
    var expSearchInput = document.getElementById("exp_q");

    document.querySelectorAll("[data-exp-status-card]").forEach(function (cardBtn) {
        cardBtn.addEventListener("click", function () {
            if (!expFilterForm || !expStatusSelect) return;
            expStatusSelect.value = cardBtn.getAttribute("data-exp-status-card") || "";
            expFilterForm.submit();
        });
    });

    if (expFilterForm) {
        expFilterForm.querySelectorAll(".fin-auto-submit").forEach(function (sel) {
            sel.addEventListener("change", function () {
                expFilterForm.submit();
            });
        });
    }

    document.querySelectorAll("[data-exp-member-filter]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            if (!expFilterForm || !expMemberSelect) return;
            expMemberSelect.value = btn.getAttribute("data-exp-member-filter") || "";
            expFilterForm.submit();
        });
    });

    if (expSearchInput) {
        expSearchInput.addEventListener("input", function () {
            var q = (expSearchInput.value || "").trim().toLowerCase();
            var rows = document.querySelectorAll("tr.exp-row");
            if (!rows.length) return;
            rows.forEach(function (row) {
                var hay = (row.getAttribute("data-exp-search") || row.textContent || "").toLowerCase();
                row.style.display = (!q || hay.indexOf(q) !== -1) ? "" : "none";
            });
        });
    }

    function closeAllExpMenus() {
        document.querySelectorAll(".exp-dropdown.is-open").forEach(function (menu) {
            menu.classList.remove("is-open", "is-up");
        });
    }

    document.querySelectorAll("[data-exp-menu-btn]").forEach(function (btn) {
        btn.addEventListener("click", function (event) {
            event.stopPropagation();
            var cell = btn.closest(".exp-actions-cell");
            var menu = cell ? cell.querySelector(".exp-dropdown") : null;
            if (!menu) return;
            var wasOpen = menu.classList.contains("is-open");
            closeAllExpMenus();
            if (!wasOpen) {
                var rect = btn.getBoundingClientRect();
                if (window.innerHeight - rect.bottom < 220) {
                    menu.classList.add("is-up");
                }
                menu.classList.add("is-open");
            }
        });
    });

    document.addEventListener("click", function (event) {
        if (!event.target.closest || !event.target.closest(".exp-actions-cell")) {
            closeAllExpMenus();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") {
            closeAllExpMenus();
        }
    });

    /* ── Expense Form: Category Travel Builder, Drag-Drop Uploader & On-Behalf-Of ── */
    var expCatSelect = document.getElementById("fin-exp-category");
    var expDescWrap = document.getElementById("fin-exp-desc-wrap");
    var expDescField = document.getElementById("exp_desc");
    var expAmountField = document.getElementById("exp_amount");
    var travelBox = document.getElementById("fin-travel-box");
    var travelAddBtn = document.getElementById("fin-add-travel-row");
    var travelBody = document.getElementById("fin-travel-tbody");
    var travelTotalEl = document.getElementById("fin-travel-total");
    var expForm = document.getElementById("fin-expense-form");

    var TRAVEL_MODES = [
        "Bus", "Local Auto", "Metro", "Cab / Taxi",
        "Train", "Flight", "Own Vehicle", "E-Rickshaw", "Other"
    ];

    function updateTravelNumbersAndTotal() {
        if (!travelBody) return;
        var total = 0;
        var rows = travelBody.querySelectorAll("tr");
        rows.forEach(function (tr, idx) {
            if (tr.cells[0]) tr.cells[0].textContent = String(idx + 1);
            var fareEl = tr.querySelector(".travel-fare");
            total += num(fareEl && fareEl.value, 0);
        });
        if (travelTotalEl) travelTotalEl.textContent = fmtMoney(total);
        if (expCatSelect && expCatSelect.value === "Travel" && expAmountField) {
            expAmountField.value = total.toFixed(2);
        }
    }

    function addTravelLegRow(destination, fare, mode) {
        if (!travelBody) return;
        var tr = document.createElement("tr");
        var tdIdx = document.createElement("td");
        tdIdx.className = "ws-muted";

        var tdDest = document.createElement("td");
        var inpDest = document.createElement("input");
        inpDest.type = "text";
        inpDest.className = "fin-input travel-dest";
        inpDest.placeholder = "e.g. Office to Client Site";
        inpDest.value = destination || "";
        tdDest.appendChild(inpDest);

        var tdFare = document.createElement("td");
        var inpFare = document.createElement("input");
        inpFare.type = "number";
        inpFare.step = "0.01";
        inpFare.min = "0";
        inpFare.className = "fin-input travel-fare";
        inpFare.placeholder = "0.00";
        if (fare !== undefined && fare !== null && fare !== "") {
            inpFare.value = String(fare);
        }
        inpFare.addEventListener("input", updateTravelNumbersAndTotal);
        tdFare.appendChild(inpFare);

        var tdMode = document.createElement("td");
        var selMode = document.createElement("select");
        selMode.className = "fin-select travel-mode";
        var curMode = mode || "Cab / Taxi";
        if (TRAVEL_MODES.indexOf(curMode) === -1 && curMode) {
            TRAVEL_MODES.push(curMode);
        }
        TRAVEL_MODES.forEach(function (m) {
            var opt = document.createElement("option");
            opt.value = m;
            opt.textContent = m;
            if (m === curMode) opt.selected = true;
            selMode.appendChild(opt);
        });
        tdMode.appendChild(selMode);

        var tdAct = document.createElement("td");
        var delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "ws-btn ws-btn--sm ws-btn--danger";
        delBtn.textContent = "Remove";
        delBtn.addEventListener("click", function () {
            tr.remove();
            updateTravelNumbersAndTotal();
        });
        tdAct.appendChild(delBtn);

        tr.appendChild(tdIdx);
        tr.appendChild(tdDest);
        tr.appendChild(tdFare);
        tr.appendChild(tdMode);
        tr.appendChild(tdAct);
        travelBody.appendChild(tr);
        updateTravelNumbersAndTotal();
    }

    if (travelBody && travelBody.getAttribute("data-travel-init")) {
        try {
            var initRows = JSON.parse(travelBody.getAttribute("data-travel-init") || "[]");
            if (Array.isArray(initRows) && initRows.length) {
                travelBody.innerHTML = "";
                initRows.forEach(function (item) {
                    addTravelLegRow(item.destination || "", item.fare || "", item.mode || "Cab / Taxi");
                });
            }
        } catch (_err) {
            /* ignore invalid initial json */
        }
    }

    function updateExpenseTravelUI() {
        if (!expCatSelect || !travelBox) return;
        var isTravel = expCatSelect.value === "Travel";
        travelBox.style.display = isTravel ? "block" : "none";
        if (expDescWrap) expDescWrap.style.display = isTravel ? "none" : "block";
        if (isTravel && travelBody && travelBody.querySelectorAll("tr").length === 0) {
            addTravelLegRow("", "", "Cab / Taxi");
        }
        if (isTravel) updateTravelNumbersAndTotal();
    }

    if (expCatSelect) {
        expCatSelect.addEventListener("change", updateExpenseTravelUI);
        updateExpenseTravelUI();
    }
    if (travelAddBtn) {
        travelAddBtn.addEventListener("click", function () {
            addTravelLegRow("", "", "Cab / Taxi");
        });
    }

    /* Multi-file Drag & Drop Uploader with Live Previews */
    var expDropzone = document.getElementById("fin-exp-dropzone");
    var expReceiptsInput = document.getElementById("exp_receipts");
    var expPreviewGrid = document.getElementById("fin-exp-preview-grid");
    var expFileCountEl = document.getElementById("fin-exp-file-count");
    var selectedExpFiles = [];

    function syncExpFilesToInput() {
        if (!expReceiptsInput || typeof DataTransfer === "undefined") return;
        var dt = new DataTransfer();
        selectedExpFiles.forEach(function (f) { dt.items.add(f); });
        expReceiptsInput.files = dt.files;
    }

    function renderExpPreviews() {
        if (!expPreviewGrid || !expFileCountEl) return;
        expPreviewGrid.innerHTML = "";
        if (!selectedExpFiles.length) {
            expFileCountEl.style.display = "none";
            return;
        }
        selectedExpFiles.forEach(function (file, idx) {
            var card = document.createElement("div");
            card.className = "exp-thumb";

            if (file.type === "application/pdf") {
                var badge = document.createElement("div");
                badge.className = "exp-thumb-name";
                badge.textContent = "PDF · " + file.name;
                card.appendChild(badge);
            } else {
                var img = document.createElement("img");
                img.src = URL.createObjectURL(file);
                img.alt = file.name;
                card.appendChild(img);
            }

            var rm = document.createElement("button");
            rm.type = "button";
            rm.className = "exp-thumb-remove";
            rm.setAttribute("aria-label", "Remove file " + file.name);
            rm.textContent = "×";
            rm.addEventListener("click", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                selectedExpFiles.splice(idx, 1);
                syncExpFilesToInput();
                renderExpPreviews();
            });
            card.appendChild(rm);
            expPreviewGrid.appendChild(card);
        });
        expFileCountEl.style.display = "block";
        expFileCountEl.textContent = selectedExpFiles.length + (selectedExpFiles.length === 1 ? " file selected" : " files selected");
    }

    function appendExpFiles(fileList) {
        Array.from(fileList || []).forEach(function (f) {
            var exists = selectedExpFiles.some(function (x) {
                return x.name === f.name && x.size === f.size;
            });
            if (!exists) selectedExpFiles.push(f);
        });
        syncExpFilesToInput();
        renderExpPreviews();
    }

    if (expDropzone && expReceiptsInput) {
        expDropzone.addEventListener("dragover", function (ev) {
            ev.preventDefault();
            expDropzone.classList.add("is-dragover");
        });
        expDropzone.addEventListener("dragleave", function () {
            expDropzone.classList.remove("is-dragover");
        });
        expDropzone.addEventListener("drop", function (ev) {
            ev.preventDefault();
            expDropzone.classList.remove("is-dragover");
            if (ev.dataTransfer && ev.dataTransfer.files) {
                appendExpFiles(ev.dataTransfer.files);
            }
        });
        expReceiptsInput.addEventListener("change", function () {
            appendExpFiles(expReceiptsInput.files);
        });
    }

    if (expForm) {
        expForm.addEventListener("submit", function () {
            var tdInput = document.getElementById("fin-travel-data");
            if (expCatSelect && expCatSelect.value === "Travel" && tdInput && travelBody) {
                var rows = [];
                travelBody.querySelectorAll("tr").forEach(function (tr) {
                    var d = (tr.querySelector(".travel-dest") || {}).value || "";
                    var f = num((tr.querySelector(".travel-fare") || {}).value, 0);
                    var m = (tr.querySelector(".travel-mode") || {}).value || "Cab / Taxi";
                    if (d.trim() || f > 0) {
                        rows.push({ destination: d.trim(), fare: f, mode: m });
                    }
                });
                tdInput.value = JSON.stringify(rows);
                if (expDescField) expDescField.disabled = true;
            }
        });
    }

    var onBehalfCb = document.getElementById("fin-exp-for-others");
    var onBehalfWrap = document.getElementById("fin-exp-behalf-wrap");
    var onBehalfSel = document.getElementById("fin-exp-emp-select");
    var onBehalfSearch = document.getElementById("fin-exp-emp-search");

    function syncOnBehalf() {
        if (!onBehalfCb || !onBehalfWrap || !onBehalfSel) return;
        var checked = !!onBehalfCb.checked;
        onBehalfWrap.style.display = checked ? "block" : "none";
        onBehalfSel.disabled = !checked;
        onBehalfSel.required = checked;
        if (!checked) onBehalfSel.value = "";
    }
    if (onBehalfCb) {
        onBehalfCb.addEventListener("change", syncOnBehalf);
        syncOnBehalf();
    }
    if (onBehalfSearch && onBehalfSel) {
        onBehalfSearch.addEventListener("input", function () {
            var q = onBehalfSearch.value.trim().toLowerCase();
            Array.from(onBehalfSel.options).forEach(function (opt, idx) {
                if (idx === 0) {
                    opt.hidden = false;
                    return;
                }
                opt.hidden = !!q && (opt.textContent || "").toLowerCase().indexOf(q) === -1;
            });
        });
    }

    /* ── Payment Form Customer Autofill & Mark Received Toggle ─────────── */
    var payCustSel = document.getElementById("fin-pay-customer");
    if (payCustSel) {
        payCustSel.addEventListener("change", function () {
            var opt = payCustSel.options[payCustSel.selectedIndex];
            if (!opt || !opt.value) return;
            var n = document.getElementById("fin-pay-cname");
            var c = document.getElementById("fin-pay-comp");
            var m = document.getElementById("fin-pay-mobile");
            var e = document.getElementById("fin-pay-email");
            if (n && opt.dataset.name) n.value = opt.dataset.name;
            if (c && opt.dataset.company !== undefined) c.value = opt.dataset.company;
            if (m && opt.dataset.phone) m.value = opt.dataset.phone;
            if (e && opt.dataset.email !== undefined) e.value = opt.dataset.email;
        });
    }

    var recNowCb = document.getElementById("fin-pay-received-now");
    var recNowFields = document.getElementById("fin-pay-received-fields");
    function syncPayReceived() {
        if (!recNowCb || !recNowFields) return;
        recNowFields.style.display = recNowCb.checked ? "block" : "none";
    }
    if (recNowCb) {
        recNowCb.addEventListener("change", syncPayReceived);
        syncPayReceived();
    }

    /* ── GST & Financial Reports Period Switcher ──────────────────────── */
    var reportTypeSel = document.getElementById("fin-report-type");
    var monthlyWrap = document.getElementById("fin-period-monthly");
    var fyWrap = document.getElementById("fin-period-fy");
    function syncReportType() {
        if (!reportTypeSel || !monthlyWrap || !fyWrap) return;
        var isFy = reportTypeSel.value === "fy";
        monthlyWrap.style.display = isFy ? "none" : "flex";
        fyWrap.style.display = isFy ? "flex" : "none";
    }
    if (reportTypeSel) {
        reportTypeSel.addEventListener("change", syncReportType);
        syncReportType();
    }
})();
