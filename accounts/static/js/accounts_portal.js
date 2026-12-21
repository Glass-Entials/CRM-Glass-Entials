/* Progressive confirmation prompt helper (Talisman script-src 'self' compliant). */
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
});
