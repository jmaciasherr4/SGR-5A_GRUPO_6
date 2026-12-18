/* Componente reutilizable de autocompletado SGR (JavaScript puro, sin librerías) */
(function (global) {
  "use strict";

  function escapar(txt) {
    return String(txt || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function crearAutocompletar(opts) {
    const input =
      typeof opts.input === "string"
        ? document.querySelector(opts.input)
        : opts.input;
    if (!input) return null;

    const tipo = opts.tipo || input.getAttribute("data-autocomplete-tipo") || "";
    if (!tipo) return null;

    const minChars = typeof opts.minChars === "number" ? opts.minChars : 1;
    const esperaMs = typeof opts.delayMs === "number" ? opts.delayMs : 250;
    const campoValor = opts.hiddenInput
      ? typeof opts.hiddenInput === "string"
        ? document.querySelector(opts.hiddenInput)
        : opts.hiddenInput
      : null;

    const parent = input.parentNode;
    if (parent && window.getComputedStyle(parent).position === "static") {
      parent.style.position = "relative";
    }

    const menu = document.createElement("div");
    menu.className = "sgr-autocomplete-list d-none";
    menu.setAttribute("role", "listbox");
    input.setAttribute("autocomplete", "off");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    if (parent) {
      parent.appendChild(menu);
    }

    let timer = null;
    let controlador = null;
    let itemsActuales = [];
    let indiceActivo = -1;
    let ultimaConsulta = null;

    function cerrar() {
      menu.classList.add("d-none");
      menu.innerHTML = "";
      itemsActuales = [];
      indiceActivo = -1;
      input.setAttribute("aria-expanded", "false");
    }

    function resaltar(nuevoIdx) {
      const opciones = menu.querySelectorAll(".sgr-autocomplete-item");
      if (!opciones.length) return;
      if (nuevoIdx < 0) nuevoIdx = opciones.length - 1;
      if (nuevoIdx >= opciones.length) nuevoIdx = 0;
      indiceActivo = nuevoIdx;
      opciones.forEach(function (el, idx) {
        el.classList.toggle("activo", idx === indiceActivo);
        el.setAttribute("aria-selected", idx === indiceActivo ? "true" : "false");
      });
    }

    function seleccionar(item) {
      if (!item) return;
      input.value = opts.formatValue ? opts.formatValue(item) : item.label || item.nombre || "";
      if (campoValor) {
        campoValor.value = item.id !== undefined ? String(item.id) : input.value;
      }
      cerrar();
      if (typeof opts.onSelect === "function") {
        opts.onSelect(item, input);
      }
      if (opts.submitOnSelect && input.form) {
        input.form.submit();
      }
    }

    function render(lista) {
      itemsActuales = Array.isArray(lista) ? lista.slice(0, 10) : [];
      indiceActivo = -1;
      if (!itemsActuales.length) {
        menu.innerHTML =
          '<div class="sgr-autocomplete-empty">Sin coincidencias encontradas</div>';
        menu.classList.remove("d-none");
        input.setAttribute("aria-expanded", "true");
        return;
      }

      menu.innerHTML = itemsActuales
        .map(function (it, idx) {
          const titulo = escapar(it.label || it.nombre || "");
          const sub = it.sublabel ? '<div class="sgr-ac-sub">' + escapar(it.sublabel) + "</div>" : "";
          return (
            '<button type="button" role="option" aria-selected="false" class="sgr-autocomplete-item" data-idx="' +
            idx +
            '">' +
            '<div class="sgr-ac-title">' +
            titulo +
            "</div>" +
            sub +
            "</button>"
          );
        })
        .join("");

      menu.querySelectorAll(".sgr-autocomplete-item").forEach(function (btn) {
        btn.addEventListener("mousedown", function (ev) {
          ev.preventDefault();
          const idx = parseInt(btn.getAttribute("data-idx"), 10);
          seleccionar(itemsActuales[idx]);
        });
      });

      menu.classList.remove("d-none");
      input.setAttribute("aria-expanded", "true");
    }

    function consultar(termino) {
      if (termino.length < minChars) {
        cerrar();
        return;
      }
      if (termino === ultimaConsulta && !menu.classList.contains("d-none")) {
        return;
      }
      ultimaConsulta = termino;

      if (controlador) {
        controlador.abort();
      }
      controlador = new AbortController();

      const extra =
        typeof opts.extraParams === "function" ? opts.extraParams() : "";
      const url =
        "/api/autocompletar/" +
        encodeURIComponent(tipo) +
        "/?q=" +
        encodeURIComponent(termino) +
        (extra ? "&" + extra : "");

      fetch(url, {
        credentials: "same-origin",
        headers: { "X-Requested-With": "XMLHttpRequest" },
        signal: controlador.signal,
      })
        .then(function (r) {
          if (!r.ok) return { ok: false, resultados: [] };
          return r.json();
        })
        .then(function (data) {
          if (data && data.ok) {
            render(data.resultados || []);
          } else {
            cerrar();
          }
        })
        .catch(function (err) {
          if (err && err.name === "AbortError") return;
          cerrar();
        });
    }

    input.addEventListener("input", function () {
      if (campoValor && opts.clearHiddenOnInput !== false) {
        campoValor.value = "";
      }
      const val = (input.value || "").trim();
      clearTimeout(timer);
      if (val.length < minChars) {
        ultimaConsulta = null;
        cerrar();
        return;
      }
      timer = setTimeout(function () {
        consultar(val);
      }, esperaMs);
    });

    input.addEventListener("focus", function () {
      const val = (input.value || "").trim();
      if (minChars === 0 && val.length === 0) {
        consultar("");
      }
    });

    input.addEventListener("keydown", function (ev) {
      if (menu.classList.contains("d-none")) {
        if (ev.key === "ArrowDown" && minChars === 0) {
          consultar((input.value || "").trim());
        }
        return;
      }
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        resaltar(indiceActivo + 1);
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        resaltar(indiceActivo - 1);
      } else if (ev.key === "Enter" && indiceActivo >= 0 && itemsActuales[indiceActivo]) {
        ev.preventDefault();
        seleccionar(itemsActuales[indiceActivo]);
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        cerrar();
      }
    });

    document.addEventListener("click", function (ev) {
      if (!input.contains(ev.target) && !menu.contains(ev.target)) {
        cerrar();
      }
    });

    return { cerrar: cerrar };
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-autocomplete-tipo]").forEach(function (el) {
      if (el.getAttribute("data-autocomplete-manual") === "1") return;
      const hiddenSel = el.getAttribute("data-autocomplete-target") || "";
      const minC = parseInt(el.getAttribute("data-autocomplete-min") || "1", 10);
      const submitSel = el.getAttribute("data-autocomplete-submit") === "1";
      crearAutocompletar({
        input: el,
        tipo: el.getAttribute("data-autocomplete-tipo"),
        hiddenInput: hiddenSel || null,
        minChars: isNaN(minC) ? 1 : minC,
        submitOnSelect: submitSel,
      });
    });
  });

  global.SGRAutocompletar = { init: crearAutocompletar };
})(window);
