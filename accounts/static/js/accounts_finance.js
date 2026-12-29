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

    function syncRowDimDrawer(tr) {
        if (!tr) return;
        var fm = tr.querySelector(".fin-formula");
        var drawer = tr.querySelector(".qt-dim-drawer");
        if (fm && drawer) {
            drawer.classList.toggle("is-open", fm.value === "area_sqft");
        }
    }

    function renumberDocRows() {
        if (!itemsTbody) return;
        itemsTbody.querySelectorAll("tr.fin-item-row").forEach(function (tr, idx) {
            var numEl = tr.querySelector(".qt-row-num");
            if (numEl) numEl.textContent = String(idx + 1);
            syncRowDimDrawer(tr);
        });
    }

    function recalcDocRow(tr) {
        if (!tr) return { taxable: 0, gst: 0, gstRate: 18, total: 0 };
        var formulaEl = tr.querySelector(".fin-formula");
        var widthEl = tr.querySelector(".fin-width");
        var heightEl = tr.querySelector(".fin-height");
        var qtyEl = tr.querySelector(".fin-qty");
        var cQtyEl = tr.querySelector(".fin-cqty");
        var rateEl = tr.querySelector(".fin-rate");
        var discEl = tr.querySelector(".fin-disc");
        var discTypeEl = tr.querySelector(".fin-disc-type");
        var gstEl = tr.querySelector(".fin-gst");

        var formula = formulaEl ? formulaEl.value : "standard";
        var w = num(widthEl && widthEl.value, 0);
        var h = num(heightEl && heightEl.value, 0);
        var qty = num(qtyEl && qtyEl.value, 1);
        var cQtyRaw = cQtyEl ? cQtyEl.value.trim() : "";

        if (formula === "area_sqft" && w > 0 && h > 0 && cQtyEl) {
            var area = ((w * h) / 144.0) * qty;
            cQtyEl.value = area.toFixed(2);
            cQtyRaw = cQtyEl.value;
        }

        var effQty = cQtyRaw !== "" ? num(cQtyRaw, qty) : qty;
        var base = effQty * num(rateEl && rateEl.value, 0);
        var disc = num(discEl && discEl.value, 0);
        var discType = discTypeEl ? discTypeEl.value : "flat";
        var discAmt = discType === "percent" ? (base * disc) / 100.0 : disc;
        var taxable = Math.max(base - discAmt, 0);
        var gstRate = num(gstEl && gstEl.value, 18);
        var gstAmt = (taxable * gstRate) / 100.0;
        var lineTotal = taxable + gstAmt;

        var totalCell = tr.querySelector(".fin-row-total");
        if (totalCell) totalCell.textContent = fmtMoney(lineTotal);
        var subCell = tr.querySelector(".qt-line-sub");
        if (subCell) subCell.textContent = fmtMoney(taxable) + " + GST " + fmtMoney(gstAmt);
        return { taxable: taxable, gst: gstAmt, gstRate: gstRate, total: lineTotal };
    }

    function recalcDocTotals() {
        if (!itemsTbody) return;
        renumberDocRows();
        var subtotal = 0;
        var buckets = {};
        itemsTbody.querySelectorAll("tr.fin-item-row").forEach(function (tr) {
            var res = recalcDocRow(tr);
            subtotal += res.taxable;
            buckets[res.gstRate] = (buckets[res.gstRate] || 0) + res.taxable;
        });

        var totDiscEl = document.getElementById("fin-total-discount");
        var totDiscTypeEl = document.getElementById("fin-total-discount-type");
        var addChgEl = document.getElementById("fin-additional-charges");
        var addChgTaxEl = document.getElementById("fin-additional-taxable");
        var isIgstEl = document.getElementById("fin-is-igst");

        var rawDisc = num(totDiscEl && totDiscEl.value, 0);
        var discType = totDiscTypeEl ? totDiscTypeEl.value : "flat";
        var discAmt = discType === "percent" ? (subtotal * rawDisc) / 100.0 : rawDisc;
        var taxableBase = Math.max(subtotal - discAmt, 0);
        var charges = num(addChgEl && addChgEl.value, 0);
        var chargesTaxable = !!(addChgTaxEl && addChgTaxEl.checked);
        var isIgst = !!(isIgstEl && isIgstEl.checked);

        var sgst = 0;
        var cgst = 0;
        var igst = 0;
        var slabEntries = [];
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

        var gstTotal = sgst + cgst + igst;
        var grandTotal = taxableBase + gstTotal + (chargesTaxable ? 0 : charges);

        var elSub = document.getElementById("fin-disp-subtotal");
        var elCgst = document.getElementById("fin-disp-cgst");
        var elSgst = document.getElementById("fin-disp-sgst");
        var elIgst = document.getElementById("fin-disp-igst");
        var elGrand = document.getElementById("fin-disp-grand-total");

        if (elSub) elSub.textContent = fmtMoney(subtotal);
        if (elCgst) elCgst.textContent = fmtMoney(cgst);
        if (elSgst) elSgst.textContent = fmtMoney(sgst);
        if (elIgst) elIgst.textContent = fmtMoney(igst);
        if (elGrand) elGrand.textContent = fmtMoney(grandTotal);

        var elDiscDisp = document.getElementById("qt-disp-discount");
        var elChgDisp = document.getElementById("qt-disp-charges");
        var elStickyTot = document.getElementById("qt-sticky-total");
        var elWords = document.getElementById("qt-words-text");
        var elRowCgst = document.getElementById("qt-row-cgst");
        var elRowSgst = document.getElementById("qt-row-sgst");
        var elRowIgst = document.getElementById("qt-row-igst");
        var elSlabs = document.getElementById("qt-tax-slabs");

        if (elDiscDisp) elDiscDisp.textContent = "- " + fmtMoney(discAmt);
        if (elChgDisp) elChgDisp.textContent = fmtMoney(charges);
        if (elStickyTot) elStickyTot.textContent = fmtMoney(grandTotal);
        if (elWords) elWords.textContent = rupeesInWords(grandTotal);
        if (elRowCgst) elRowCgst.style.display = isIgst ? "none" : "flex";
        if (elRowSgst) elRowSgst.style.display = isIgst ? "none" : "flex";
        if (elRowIgst) elRowIgst.style.display = isIgst ? "flex" : "none";

        if (elSlabs) {
            elSlabs.innerHTML = "";
            if (!slabEntries.length) {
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

    function bindRowEvents(tr) {
        if (!tr) return;
        tr.querySelectorAll("input, select").forEach(function (inp) {
            inp.addEventListener("input", recalcDocTotals);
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
                if (descInp && opt.dataset.description) descInp.value = opt.dataset.description;
                if (hsnInp && opt.dataset.hsn) hsnInp.value = opt.dataset.hsn;
                if (unitSel && opt.dataset.unit) unitSel.value = opt.dataset.unit;
                if (rateInp && opt.dataset.price) rateInp.value = opt.dataset.price;
                if (gstInp && opt.dataset.gst) gstInp.value = opt.dataset.gst;
                recalcDocTotals();
            });
        }
        var delBtn = tr.querySelector(".fin-remove-row");
        if (delBtn) {
            delBtn.addEventListener("click", function () {
                if (itemsTbody.querySelectorAll("tr.fin-item-row").length > 1) {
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
                itemsTbody.insertBefore(clone, tr.nextSibling);
                bindRowEvents(clone);
                recalcDocTotals();
            });
        }
        var grpBtn = tr.querySelector("[data-qt-toggle-group]");
        if (grpBtn) {
            grpBtn.addEventListener("click", function () {
                var wrap = tr.querySelector(".qt-item-group-pill");
                var inp = wrap ? wrap.querySelector('input[name="group_name[]"]') : null;
                if (wrap) {
                    wrap.style.display = "flex";
                    if (inp) inp.focus();
                }
            });
        }
    }

    if (itemsTbody) {
        itemsTbody.querySelectorAll("tr.fin-item-row").forEach(bindRowEvents);
        recalcDocTotals();
    }
    if (addRowBtn && templateRow && itemsTbody) {
        addRowBtn.addEventListener("click", function () {
            var clone = templateRow.content.firstElementChild.cloneNode(true);
            itemsTbody.appendChild(clone);
            bindRowEvents(clone);
            recalcDocTotals();
            var nameInp = clone.querySelector('input[name="item_name[]"]');
            if (nameInp) nameInp.focus();
        });
    }
    var addRowBottomBtn = document.getElementById("fin-btn-add-row-bottom");
    if (addRowBottomBtn && addRowBtn) {
        addRowBottomBtn.addEventListener("click", function () {
            addRowBtn.click();
        });
    }
    var addGroupBtn = document.getElementById("qt-btn-add-group");
    if (addGroupBtn && templateRow && itemsTbody) {
        addGroupBtn.addEventListener("click", function () {
            var clone = templateRow.content.firstElementChild.cloneNode(true);
            var wrap = clone.querySelector(".qt-item-group-pill");
            var grpInp = clone.querySelector('input[name="group_name[]"]');
            if (wrap) wrap.style.display = "flex";
            itemsTbody.appendChild(clone);
            bindRowEvents(clone);
            recalcDocTotals();
            if (grpInp) grpInp.focus();
        });
    }
    if (docForm) {
        ["fin-total-discount", "fin-total-discount-type", "fin-additional-charges", "fin-additional-taxable", "fin-is-igst", "advance_payment"].forEach(function (id) {
            var el = document.getElementById(id);
            if (el) {
                el.addEventListener("input", recalcDocTotals);
                el.addEventListener("change", recalcDocTotals);
            }
        });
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
