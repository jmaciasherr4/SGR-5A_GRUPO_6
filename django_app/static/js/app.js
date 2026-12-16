/* Comportamiento ligero para la interfaz SGR (sin frameworks JS) */
(function () {
  "use strict";

  const CLAVE_SIDEBAR = "sgr_sidebar_colapsado";

  document.addEventListener("DOMContentLoaded", function () {
    // Restaurar estado de barra lateral en escritorio
    try {
      if (window.localStorage.getItem(CLAVE_SIDEBAR) === "1") {
        document.body.classList.add("sidebar-colapsado");
      }
    } catch (_) {
      // Ignorar si localStorage no está disponible
    }

    const btnColapsar = document.getElementById("btn-toggle-sidebar");
    if (btnColapsar) {
      btnColapsar.addEventListener("click", function () {
        document.body.classList.toggle("sidebar-colapsado");
        const colapsado = document.body.classList.contains("sidebar-colapsado");
        try {
          window.localStorage.setItem(CLAVE_SIDEBAR, colapsado ? "1" : "0");
        } catch (_) {}
      });
    }

    // Drawer móvil / tableta
    const btnMovil = document.getElementById("btn-menu-movil");
    const backdrop = document.getElementById("sgr-sidebar-backdrop");
    if (btnMovil) {
      btnMovil.addEventListener("click", function () {
        document.body.classList.toggle("sidebar-movil-abierto");
      });
    }
    if (backdrop) {
      backdrop.addEventListener("click", function () {
        document.body.classList.remove("sidebar-movil-abierto");
      });
    }

    // Mostrar u ocultar contraseña en login
    const btnVerClave = document.getElementById("btn-toggle-password");
    const inputClave = document.getElementById("password");
    if (btnVerClave && inputClave) {
      btnVerClave.addEventListener("click", function () {
        const esPassword = inputClave.type === "password";
        inputClave.type = esPassword ? "text" : "password";
        const icono = btnVerClave.querySelector("i");
        if (icono) {
          icono.className = esPassword ? "bi bi-eye-slash" : "bi bi-eye";
        }
      });
    }

    // Rellenado rápido de cuentas de prueba (solo presente si MOSTRAR_CUENTAS_PRUEBA=true)
    const botonesDemo = document.querySelectorAll("[data-demo-username]");
    const inputUsuario = document.getElementById("username");
    if (botonesDemo.length && inputUsuario && inputClave) {
      botonesDemo.forEach(function (btn) {
        btn.addEventListener("click", function () {
          inputUsuario.value = btn.getAttribute("data-demo-username") || "";
          inputClave.value = "admin123";
          botonesDemo.forEach(function (b) {
            b.classList.remove("btn-sgr-primario");
          });
          btn.classList.add("btn-sgr-primario");
        });
      });
    }
  });
})();
