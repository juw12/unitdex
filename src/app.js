// Unitdex: three small helpers. Every page works without this file; it only adds the
// filter buttons on an area page, the instalment calculator on a project page, and
// per-salesperson WhatsApp links on a checked project page.

(function () {
  "use strict";

  // Area page: show only the cards that carry the chosen tag.
  var filterBar = document.querySelector("[data-filters]");
  if (filterBar) {
    filterBar.addEventListener("click", function (event) {
      var button = event.target.closest("button[data-filter]");
      if (!button) {
        return;
      }
      var wanted = button.getAttribute("data-filter");
      filterBar.querySelectorAll("button").forEach(function (other) {
        other.setAttribute("aria-pressed", other === button ? "true" : "false");
      });
      var shown = 0;
      document.querySelectorAll("[data-tags]").forEach(function (card) {
        var tags = card.getAttribute("data-tags").split(" ");
        var visible = wanted === "all" || tags.indexOf(wanted) !== -1;
        card.hidden = !visible;
        if (visible) {
          shown += 1;
        }
      });
      var counter = document.querySelector("[data-shown]");
      if (counter) {
        counter.textContent = shown;
      }
    });
  }

  // Project page: monthly instalment, fixed rate, equal payments (annuity).
  var calculator = document.querySelector("[data-calc]");
  if (calculator) {
    var rupiah = function (amount) {
      return "Rp" + Math.round(amount).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    };
    var update = function () {
      var price = parseFloat(calculator.querySelector("[name=price]").value);
      var downPercent = parseFloat(calculator.querySelector("[name=down]").value.replace(",", "."));
      var years = parseFloat(calculator.querySelector("[name=years]").value);
      var ratePercent = parseFloat(calculator.querySelector("[name=rate]").value.replace(",", "."));
      var output = calculator.querySelector("output");
      if (!(price > 0) || !(years > 0) || !(ratePercent >= 0) || !(downPercent >= 0)) {
        output.textContent = "Isi harga, uang muka, lama cicilan dan bunga.";
        return;
      }
      var loan = price * (1 - downPercent / 100);
      var months = Math.round(years * 12);
      var monthlyRate = ratePercent / 100 / 12;
      var payment = monthlyRate === 0 ? loan / months : (loan * monthlyRate) / (1 - Math.pow(1 + monthlyRate, -months));
      output.textContent =
        "Perkiraan cicilan " + rupiah(payment) + " per bulan. Uang muka " + rupiah(price - loan) + ", pinjaman " + rupiah(loan) + ".";
    };
    calculator.addEventListener("input", update);
    update();
  }

  // Checked project page: a link that ends in ?s=<code> points every WhatsApp button at that
  // salesperson. Without the code, or with an unknown one, the buttons keep the marketing number.
  var salesHolder = document.querySelector("[data-sales]");
  if (salesHolder) {
    var people = {};
    try {
      people = JSON.parse(salesHolder.getAttribute("data-sales")) || {};
    } catch (error) {
      people = {};
    }
    var code = (new URLSearchParams(window.location.search).get("s") || "").toLowerCase();
    var person = Object.prototype.hasOwnProperty.call(people, code) ? people[code] : null;
    if (person && /^[0-9]+$/.test(person.wa)) {
      document.querySelectorAll("a[data-wa]").forEach(function (link) {
        var message = new URL(link.href).searchParams.get("text") || "";
        link.href = "https://wa.me/" + person.wa + "?text=" + encodeURIComponent(message + " (lewat " + person.name + ")");
      });
      var salesNote = salesHolder.querySelector("[data-sales-note]");
      if (salesNote) {
        salesNote.textContent = "Tombol WhatsApp di halaman ini terhubung ke " + person.name + ".";
        salesNote.hidden = false;
      }
    }
  }
})();
