/* Progressive confirmation, mobile sidebar drawer, accordion navigation, and privacy mask (CSP script-src 'self'). */
document.addEventListener("DOMContentLoaded", function () {
    document.addEventListener("submit", function (event) {
        var form = event.target;
        if (!form || typeof form.getAttribute !== "function") {
            return;
        }
        var msg = form.getAttribute("data-confirm-message");
        if (msg && typeof window.confirm === "function") {
            if (!window.confirm(msg)) {
                event.preventDefault();
            }
        }
    });

    var sidebar = document.getElementById("wsSidebar");
    var backdrop = document.getElementById("wsSidebarBackdrop");
    var toggleButtons = document.querySelectorAll("[data-sidebar-toggle]");
    var collapseButtons = document.querySelectorAll("[data-sidebar-collapse]");

    function setSidebarOpen(isOpen) {
        if (!sidebar) {
            return;
        }
        if (isOpen) {
            sidebar.classList.add("is-open");
            if (backdrop) {
                backdrop.classList.add("is-open");
            }
        } else {
            sidebar.classList.remove("is-open");
            if (backdrop) {
                backdrop.classList.remove("is-open");
            }
        }
    }

    function setSidebarCollapsed(isCollapsed) {
        if (!sidebar) {
            return;
        }
        sidebar.classList.toggle("is-collapsed", Boolean(isCollapsed));
        collapseButtons.forEach(function (btn) {
            btn.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
        });
    }

    toggleButtons.forEach(function (btn) {
        btn.addEventListener("click", function () {
            var openNow = sidebar && !sidebar.classList.contains("is-open");
            setSidebarOpen(Boolean(openNow));
        });
    });

    collapseButtons.forEach(function (btn) {
        btn.addEventListener("click", function () {
            if (!sidebar) {
                return;
            }
            setSidebarCollapsed(!sidebar.classList.contains("is-collapsed"));
        });
    });

    if (backdrop) {
        backdrop.addEventListener("click", function () {
            setSidebarOpen(false);
        });
    }

    /* Accordion Sidebar Navigation (auto-expand icon rail when clicking a group) */
    document.querySelectorAll("[data-nav-toggle]").forEach(function (trigger) {
        trigger.addEventListener("click", function () {
            var group = trigger.closest("[data-nav-group]");
            if (!group) {
                return;
            }
            if (sidebar && sidebar.classList.contains("is-collapsed")) {
                setSidebarCollapsed(false);
                group.classList.add("is-open");
                trigger.setAttribute("aria-expanded", "true");
                return;
            }
            var willOpen = !group.classList.contains("is-open");
            group.classList.toggle("is-open", willOpen);
            trigger.setAttribute("aria-expanded", willOpen ? "true" : "false");
        });
    });

    var privacyBtn = document.querySelector("[data-privacy-toggle]");
    if (privacyBtn) {
        var masked = false;
        privacyBtn.addEventListener("click", function () {
            masked = !masked;
            privacyBtn.setAttribute("aria-pressed", masked ? "true" : "false");
            var labelEl = privacyBtn.querySelector("[data-privacy-label]");
            if (labelEl) {
                labelEl.textContent = masked ? "Show Figures" : "Hide Figures";
            }
            document.querySelectorAll(".ws-sensitive").forEach(function (el) {
                if (!el.hasAttribute("data-raw-value")) {
                    el.setAttribute("data-raw-value", el.textContent || "");
                }
                if (masked) {
                    var prefix = el.getAttribute("data-mask-prefix") || "";
                    el.textContent = prefix ? prefix + " ••••" : "••••";
                } else {
                    el.textContent = el.getAttribute("data-raw-value") || "";
                }
            });
        });
    }
});
