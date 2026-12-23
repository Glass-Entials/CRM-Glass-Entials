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

    /* ── Quotation / Invoice Line-Item Engine ─────────────────────────── */
    var docForm = document.getElementById("acc-fin-doc-form");
    var itemsTbody = document.getElementById("fin-items-tbody");
    var templateRow = document.getElementById("fin-item-row-template");
    var addRowBtn = document.getElementById("fin-btn-add-row");

    function recalcDocRow(tr) {
        if (!tr) return { base: 0, gst: 0, total: 0 };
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
        return { taxable: taxable, gst: gstAmt, gstRate: gstRate, total: lineTotal };
    }

    function recalcDocTotals() {
        if (!itemsTbody) return;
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
        Object.keys(buckets).forEach(function (rateKey) {
            var rate = num(rateKey, 18);
            var taxable = buckets[rateKey];
            var scale = subtotal > 0 ? taxableBase / subtotal : 1;
            var scaled = taxable * scale;
            if (chargesTaxable && subtotal > 0) {
                scaled += charges * (taxable / subtotal);
            }
            if (isIgst) {
                igst += (scaled * rate) / 100.0;
            } else {
                sgst += (scaled * (rate / 2.0)) / 100.0;
                cgst += (scaled * (rate / 2.0)) / 100.0;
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
        });
    }
    if (docForm) {
        ["fin-total-discount", "fin-total-discount-type", "fin-additional-charges", "fin-additional-taxable", "fin-is-igst"].forEach(function (id) {
            var el = document.getElementById(id);
            if (el) {
                el.addEventListener("input", recalcDocTotals);
                el.addEventListener("change", recalcDocTotals);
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
