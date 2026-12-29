/* GlassEntials Accounts Portal — CSP-Safe Finance Interactive Script */
(function () {
    "use strict";

    function num(val, fallback) {
        var n = parseFloat(val);
        return Number.isFinite(n) ? n : (fallback || 0);
    }

    function fmtMoney(val) {
        return "₹" + num(val, 0).toLocaleString("en-IN", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
    }

    /* ── Print Triggers ───────────────────────────────────────────────── */
    document.querySelectorAll("[data-print-trigger]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            window.print();
        });
    });

    function rupeesInWords(amount) {
        var whole = Math.floor(Math.max(0, num(amount, 0)));
        var paise = Math.round((Math.max(0, num(amount, 0)) - whole) * 100);
        if (whole === 0 && paise === 0) return "Zero Rupees Only";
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
        var out = "Rupees " + convertWhole(whole);
        if (paise > 0) out += " and " + twoDigits(paise) + " Paise";
        return out + " Only";
    }

    /* ── Quotation / Invoice Line-Item Engine ─────────────────────────── */
    var docForm = document.getElementById("acc-fin-doc-form");
    var itemsTbody = document.getElementById("fin-items-tbody");
    var templateRow = document.getElementById("fin-item-row-template");
    var addRowBtn = document.getElementById("fin-btn-add-row");
    var cfgDecimalsSel = document.getElementById("qt-cfg-decimals");
    var cfgFormulaSel = document.getElementById("qt-cfg-formula");
    var qtDecimals = 2;

    try {
        var savedDec = parseInt(localStorage.getItem("qt_decimals") || "2", 10);
        if (savedDec >= 2 && savedDec <= 4) qtDecimals = savedDec;
    } catch (_e) {}
    if (cfgDecimalsSel) cfgDecimalsSel.value = String(qtDecimals);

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
        var qty = num(qtyEl && qtyEl.value, 1);
        var unitVal = unitEl ? unitEl.value : "Sq.Ft";
        var uomVal = uomEl ? uomEl.value : "Inch";
        var effQty = qty;

        if (isRefCard && chAreaEl) {
            if (w > 0 && h > 0 && ["Sq.Ft", "Sq.M", "Sq.ft"].indexOf(unitVal) !== -1) {
                if (chAreaEl.dataset.manual !== "true") {
                    var perPieceArea = computeGlassAreaPerPiece(w, h, unitVal, uomVal, formula);
                    chAreaEl.value = perPieceArea.toFixed(qtDecimals);
                }
            } else if (w === 0 && h === 0 && chAreaEl.dataset.manual !== "true") {
                chAreaEl.value = "0";
            }

            var chAreaVal = num(chAreaEl.value, 0);
            if (chAreaVal > 0) {
                effQty = chAreaVal * qty;
                if (cQtyEl) cQtyEl.value = effQty.toFixed(qtDecimals);
            } else {
                effQty = qty;
                if (cQtyEl) cQtyEl.value = "";
            }
            if (cUnitDisp) cUnitDisp.textContent = effQty.toFixed(qtDecimals);
        } else {
            var cQtyRaw = cQtyEl ? cQtyEl.value.trim() : "";
            if (formula === "area_sqft" && w > 0 && h > 0 && cQtyEl) {
                var area = ((w * h) / 144.0) * qty;
                cQtyEl.value = area.toFixed(qtDecimals);
                cQtyRaw = cQtyEl.value;
            }
            effQty = cQtyRaw !== "" ? num(cQtyRaw, qty) : qty;
        }

        var base = effQty * num(rateEl && rateEl.value, 0);
        var disc = num(discEl && discEl.value, 0);
        var discType = discTypeEl ? discTypeEl.value : "flat";
        var discAmt = discType === "percent" ? (base * disc) / 100.0 : disc;
        var taxable = Math.max(base - discAmt, 0);
        var taxCfg = getTaxConfig();
        var isTaxNone = String(taxCfg.tax_type || "GST (India)").trim().toUpperCase() === "NONE";
        var rawGstVal = gstEl ? String(gstEl.value).trim() : "";
        var gstRate = isTaxNone ? 0 : (rawGstVal === "" ? 18 : num(rawGstVal, 18));
        var gstAmt = (taxable * gstRate) / 100.0;
        var lineTotal = taxable + gstAmt;

        var totalCell = tr.querySelector(".fin-row-total");
        if (totalCell) totalCell.textContent = fmtMoney(lineTotal);
        var amtDisp = tr.querySelector(".qt-amt-disp");
        if (amtDisp) amtDisp.value = taxable.toFixed(qtDecimals);
        var totDisp = tr.querySelector(".qt-tot-disp");
        if (totDisp) totDisp.value = lineTotal.toFixed(qtDecimals);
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
        var chgRawEl = document.getElementById("qt-chg-raw-input");
        var chgTypeEl = document.getElementById("qt-chg-type-sel");
        var addChgTaxEl = document.getElementById("fin-additional-taxable");
        var isIgstEl = document.getElementById("fin-is-igst");

        var rawDisc = num(totDiscEl && totDiscEl.value, 0);
        var discType = totDiscTypeEl ? totDiscTypeEl.value : "flat";
        var discAmt = discType === "percent" ? (subtotal * rawDisc) / 100.0 : rawDisc;
        var taxableBase = Math.max(subtotal - discAmt, 0);

        // Support Refrens Quotation ₹ / % extra charges synced into hidden #fin-additional-charges
        var charges = 0;
        if (chgRawEl && addChgEl) {
            var rawChg = Math.max(0, num(chgRawEl.value, 0));
            var chgType = chgTypeEl ? chgTypeEl.value : "flat";
            charges = chgType === "percent" ? (subtotal * rawChg) / 100.0 : rawChg;
            addChgEl.value = charges.toFixed(2);
        } else {
            charges = num(addChgEl && addChgEl.value, 0);
        }

        var chargesTaxable = !!(addChgTaxEl && addChgTaxEl.checked);
        var isIgst = !!(isIgstEl && isIgstEl.checked);
        var taxCfg = getTaxConfig();
        var taxType = String(taxCfg.tax_type || "GST (India)").trim() || "GST (India)";
        var taxIsNone = taxType.toUpperCase() === "NONE";
        var taxIsIndiaGst = taxType === "GST (India)";
        var cessRate = taxIsNone ? 0 : Math.max(0, num(taxCfg.cess_rate, 0));

        var sgst = 0;
        var cgst = 0;
        var igst = 0;
        var slabEntries = [];
        if (!taxIsNone) {
            Object.keys(buckets).sort(function (a, b) { return num(a, 0) - num(b, 0); }).forEach(function (rateKey) {
                var rate = num(rateKey, 18);
                var taxable = buckets[rateKey];
                if (taxable <= 0 && (!chargesTaxable || charges <= 0)) return;
                var scale = subtotal > 0 ? taxableBase / subtotal : 1;
                var scaled = taxable * scale;
                if (chargesTaxable && subtotal > 0) {
                    scaled += charges * (taxable / subtotal);
                }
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
        var cessBase = taxableBase + (chargesTaxable ? charges : 0);
        var cessAmt = (cessBase * cessRate) / 100.0;
        var grandTotal = taxableBase + gstTotal + cessAmt + (chargesTaxable ? 0 : charges);

        var elSub = document.getElementById("fin-disp-subtotal");
        var elCgst = document.getElementById("fin-disp-cgst");
        var elSgst = document.getElementById("fin-disp-sgst");
        var elIgst = document.getElementById("fin-disp-igst");
        var elGstTotal = document.getElementById("qt-disp-gst-total");
        var elTaxLbl = document.getElementById("qt-sum-tax-label");
        var elGrand = document.getElementById("fin-disp-grand-total");

        if (elSub) elSub.textContent = fmtMoney(subtotal);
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

    function applySavedColVisibilityToDoc() {
        var colCheckboxes = document.querySelectorAll("[data-qt-col-toggle]");
        if (!colCheckboxes.length) return;
        var saved = {};
        try { saved = JSON.parse(localStorage.getItem("qt_ref_col_vis") || "{}"); } catch (_e) {}
        colCheckboxes.forEach(function (cb) {
            var key = cb.getAttribute("data-qt-col-toggle");
            if (Object.prototype.hasOwnProperty.call(saved, key)) {
                cb.checked = !!saved[key];
            }
            var show = cb.checked;
            key.split(",").forEach(function (cls) {
                document.querySelectorAll("." + cls.trim()).forEach(function (el) {
                    el.classList.toggle("qt-col-hidden", !show);
                });
            });
        });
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

    function bindRowEvents(tr) {
        if (!tr) return;
        tr.querySelectorAll("input, select").forEach(function (inp) {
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
                    imgThumb.style.display = "inline-block";
                    var drawer = tr.querySelector(".qt-ref-extra-drawer");
                    if (drawer) drawer.classList.add("is-open");
                }
            });
        }
        var delBtn = tr.querySelector(".fin-remove-row");
        if (delBtn) {
            delBtn.addEventListener("click", function () {
                if (itemsTbody.querySelectorAll(".fin-item-row").length > 1) {
                    tr.remove();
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

    [
        ["qt-btn-cfg-gst", "qt-drawer-gst"],
        ["qt-btn-cfg-num", "qt-drawer-num"],
        ["qt-btn-cfg-cols", "qt-drawer-cols"],
    ].forEach(function (pair) {
        var btn = document.getElementById(pair[0]);
        var drw = document.getElementById(pair[1]);
        if (btn && drw) {
            btn.addEventListener("click", function () {
                var wasOpen = drw.classList.contains("is-open");
                document.querySelectorAll(".qt-ref-config-drawer").forEach(function (d) { d.classList.remove("is-open"); });
                document.querySelectorAll(".qt-ref-tool-btn").forEach(function (b) { b.classList.remove("is-active"); });
                if (!wasOpen) {
                    drw.classList.add("is-open");
                    btn.classList.add("is-active");
                }
            });
        }
    });

    var applyGstAllBtn = document.getElementById("qt-apply-gst-all");
    var defGstApplySel = document.getElementById("qt-default-gst-apply");
    if (applyGstAllBtn && defGstApplySel && itemsTbody) {
        applyGstAllBtn.addEventListener("click", function () {
            itemsTbody.querySelectorAll(".fin-gst").forEach(function (inp) {
                inp.value = defGstApplySel.value;
            });
            recalcDocTotals();
        });
    }

    if (cfgDecimalsSel) {
        cfgDecimalsSel.addEventListener("change", function () {
            qtDecimals = Math.min(4, Math.max(2, parseInt(cfgDecimalsSel.value || "2", 10)));
            try { localStorage.setItem("qt_decimals", String(qtDecimals)); } catch (_e) {}
            recalcDocTotals();
        });
    }

    if (cfgFormulaSel) {
        cfgFormulaSel.addEventListener("change", function () {
            if (itemsTbody) {
                itemsTbody.querySelectorAll(".qt-ch-area").forEach(function (ca) { delete ca.dataset.manual; });
            }
            recalcDocTotals();
        });
    }

    document.querySelectorAll("[data-qt-col-toggle]").forEach(function (cb) {
        cb.addEventListener("change", function () {
            var state = {};
            document.querySelectorAll("[data-qt-col-toggle]").forEach(function (box) {
                state[box.getAttribute("data-qt-col-toggle")] = !!box.checked;
            });
            try { localStorage.setItem("qt_ref_col_vis", JSON.stringify(state)); } catch (_e) {}
            applySavedColVisibilityToDoc();
        });
    });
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
        var chgEditor = document.getElementById("qt-chg-editor");
        var rmChgBtn = document.getElementById("qt-chg-rm");
        var chgTaxTag = document.getElementById("qt-chg-tax-tag");
        var chgTaxCb = document.getElementById("fin-additional-taxable");

        function updateChgTaxTagText(isTaxable) {
            if (!chgTaxTag) return;
            var dispSpan = document.getElementById("qt-disp-charges");
            var amtText = dispSpan ? dispSpan.textContent : "₹0.00";
            chgTaxTag.textContent = (isTaxable ? "With Tax" : "Without Tax") + " · ";
            if (dispSpan) {
                chgTaxTag.appendChild(dispSpan);
            } else {
                var s = document.createElement("span");
                s.id = "qt-disp-charges";
                s.textContent = amtText;
                chgTaxTag.appendChild(s);
            }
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
                    if (chgTaxCb) chgTaxCb.checked = withTax;
                    updateChgTaxTagText(withTax);
                    if (chgEditor) chgEditor.classList.add("is-open");
                    chgDropdown.classList.remove("is-open");
                    addChgBtn.classList.remove("is-open");
                    addChgBtn.setAttribute("aria-expanded", "false");
                    var lblInp = document.getElementById("qt-chg-label");
                    if (lblInp && !String(lblInp.value || "").trim()) {
                        lblInp.value = "Extra Charges";
                    }
                    recalcDocTotals();
                    var rawInp = document.getElementById("qt-chg-raw-input");
                    if (rawInp) {
                        rawInp.focus();
                        if (typeof rawInp.select === "function") rawInp.select();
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

        if (rmChgBtn && chgEditor) {
            rmChgBtn.addEventListener("click", function () {
                var rawInp = document.getElementById("qt-chg-raw-input");
                var hidInp = document.getElementById("fin-additional-charges");
                var typSel = document.getElementById("qt-chg-type-sel");
                var lblInp = document.getElementById("qt-chg-label");
                if (rawInp) rawInp.value = "0";
                if (hidInp) hidInp.value = "0";
                if (typSel) typSel.value = "flat";
                if (chgTaxCb) chgTaxCb.checked = false;
                if (lblInp) lblInp.value = "Extra Charges";
                chgEditor.classList.remove("is-open");
                updateChgTaxTagText(false);
                recalcDocTotals();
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
            taxCessBtn.addEventListener("click", function () {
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
    document.querySelectorAll("[data-qt-doctype-btn]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            var dtVal = btn.getAttribute("data-qt-doctype-btn");
            if (docTypeSel) docTypeSel.value = dtVal;
            document.querySelectorAll("[data-qt-doctype-btn]").forEach(function (b) {
                b.classList.toggle("is-active", b === btn);
            });
            if (titleInp && (titleInp.value === "Quotation" || titleInp.value === "Proforma Invoice" || !titleInp.value.trim())) {
                titleInp.value = dtVal;
            }
        });
    });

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

    var qtCustSel = document.getElementById("customer_id");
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

    function updateClientPreviewCard(applyAutoTax) {
        if (!qtCustSel || !qtCustPreview) return;
        var opt = qtCustSel.options[qtCustSel.selectedIndex];
        if (!opt || !opt.value) {
            qtCustPreview.innerHTML = '<span class="ws-muted">Select a CRM customer above to preview GSTIN, billing address, and auto-detect CGST/SGST vs IGST.</span>';
            if (qtPlaceBadge) qtPlaceBadge.textContent = "Supply: Auto";
            return;
        }
        var d = opt.dataset;
        var lines = [];
        lines.push("<strong>" + (d.company || d.name || "Customer") + "</strong>");
        if (d.company && d.name && d.company !== d.name) lines.push("Contact: " + d.name);
        if (d.gstin) lines.push("GSTIN: <strong>" + d.gstin + "</strong>");
        var loc = [d.address, d.city, d.state].filter(Boolean).join(", ");
        if (loc) lines.push(loc);
        var contactParts = [d.phone, d.email].filter(Boolean);
        if (contactParts.length) lines.push(contactParts.join(" · "));

        qtCustPreview.textContent = "";
        lines.forEach(function (htmlLine, idx) {
            var div = document.createElement("div");
            if (idx === 0) {
                var s = document.createElement("strong");
                s.textContent = d.company || d.name || "Customer";
                div.appendChild(s);
            } else {
                div.textContent = htmlLine.replace(/<\/?strong>/g, "");
            }
            qtCustPreview.appendChild(div);
        });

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
                    Array.from(posSelSync.options).forEach(function (opt) {
                        if (opt.value.toLowerCase() === custState) posSelSync.value = opt.value;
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

    if (qtCustSel) {
        qtCustSel.addEventListener("change", function () {
            updateClientPreviewCard(true);
        });
        updateClientPreviewCard(false);
    }
    if (qtCustSearch && qtCustSel) {
        qtCustSearch.addEventListener("input", function () {
            var q = qtCustSearch.value.trim().toLowerCase();
            Array.from(qtCustSel.options).forEach(function (opt, idx) {
                if (idx === 0) { opt.hidden = false; return; }
                opt.hidden = !!q && (opt.textContent || "").toLowerCase().indexOf(q) === -1;
            });
        });
    }

    var saveDraftBtn = document.getElementById("qt-btn-save-draft");
    var qStatusSel = document.getElementById("q_status_sel");
    if (saveDraftBtn && qStatusSel) {
        saveDraftBtn.addEventListener("click", function () {
            qStatusSel.value = "Draft";
        });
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
    if (sigUploadInp && sigPreviewImg) {
        sigUploadInp.addEventListener("change", function () {
            var f = sigUploadInp.files && sigUploadInp.files[0];
            if (f && f.type && f.type.indexOf("image/") === 0) {
                sigPreviewImg.src = URL.createObjectURL(f);
                sigPreviewImg.style.display = "inline-block";
            }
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
