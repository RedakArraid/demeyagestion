// L'application peut être installée sur les navigateurs compatibles.
// Aucune page authentifiée ni donnée privée ne sont mises en cache.
if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("/sw.js", {scope: "/"}).catch(() => {});
}

document.addEventListener("DOMContentLoaded", () => {
  const header = document.querySelector(".site-header");
  const toggle = document.querySelector(".nav-toggle");
  const nav = document.getElementById("main-nav");
  if (header && toggle && nav) {
    header.classList.add("js-nav");
    const closeMenu = () => {
      header.classList.remove("nav-open");
      toggle.setAttribute("aria-expanded", "false");
    };

    toggle.addEventListener("click", () => {
      const isOpen = header.classList.toggle("nav-open");
      toggle.setAttribute("aria-expanded", String(isOpen));
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && header.classList.contains("nav-open")) {
        closeMenu();
        toggle.focus();
      }
    });
  }

  const sidebar = document.querySelector(".app-sidebar");
  const sidebarToggle = document.querySelector(".sidebar-toggle");
  const sidebarNav = document.getElementById("sidebar-nav");
  if (sidebar && sidebarToggle && sidebarNav) {
    sidebar.classList.add("js-sidebar");
    const closeSidebar = () => {
      sidebar.classList.remove("sidebar-open");
      sidebarToggle.setAttribute("aria-expanded", "false");
    };

    sidebarToggle.addEventListener("click", () => {
      const isOpen = sidebar.classList.toggle("sidebar-open");
      sidebarToggle.setAttribute("aria-expanded", String(isOpen));
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && sidebar.classList.contains("sidebar-open")) {
        closeSidebar();
        sidebarToggle.focus();
      }
    });
  }

  const photoInput = document.getElementById("id_card_photo");
  const preview = document.getElementById("member-card-photo-preview");
  const placeholder = document.getElementById("member-card-photo-placeholder");
  if (photoInput && preview) {
    let previewUrl = null;
    photoInput.addEventListener("change", () => {
      const file = photoInput.files && photoInput.files[0];
      if (!file) return;
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      previewUrl = URL.createObjectURL(file);
      preview.src = previewUrl;
      preview.hidden = false;
      if (placeholder) placeholder.hidden = true;
    });
  }

  const amountInput = document.getElementById("id_amount");
  const amountChips = document.querySelectorAll(".amount-chip[data-amount]");
  const paymentForm = document.getElementById("payment-declare-form");
  if (amountInput && amountChips.length) {
    const syncChips = () => {
      const current = parseFloat(String(amountInput.value || "").replace(",", "."));
      amountChips.forEach((chip) => {
        chip.classList.toggle("is-active", Number(chip.dataset.amount) === current);
      });
    };
    amountChips.forEach((chip) => {
      chip.addEventListener("click", () => {
        amountInput.value = chip.dataset.amount;
        if (chip.dataset.loanId) {
          const loanSelect = document.getElementById("id_loan");
          if (loanSelect) loanSelect.value = chip.dataset.loanId;
        }
        syncChips();
        amountInput.focus();
      });
    });
    amountInput.addEventListener("input", syncChips);
    syncChips();
  }

  if (paymentForm) {
    const duesPanel = document.getElementById("payment-dues-panel");
    const loanPanel = document.getElementById("payment-loan-panel");
    const purposeRadios = paymentForm.querySelectorAll('input[name="purpose"]');
    const dueCheckboxes = paymentForm.querySelectorAll('input[name="target_dues"]');
    let dueMap = {};
    try {
      const el = document.getElementById("payment-due-amounts");
      if (el) dueMap = JSON.parse(el.textContent);
    } catch (_) {}

    const syncPaymentSide = () => {
      const selected = paymentForm.querySelector('input[name="purpose"]:checked');
      const isLoan = selected && selected.value === "loan";
      if (duesPanel) duesPanel.hidden = Boolean(isLoan);
      if (loanPanel) loanPanel.hidden = !isLoan;
      paymentForm.querySelectorAll(".side-choice-card").forEach((card) => {
        const input = card.querySelector('input[name="purpose"]');
        card.classList.toggle("is-active", Boolean(input && input.checked));
      });
    };

    purposeRadios.forEach((radio) => {
      radio.addEventListener("change", () => {
        syncPaymentSide();
        if (radio.value === "loan" && amountInput) {
          const firstLoanChip = document.querySelector("#loan-quick-amounts [data-amount]");
          if (firstLoanChip && !amountInput.value) {
            amountInput.value = firstLoanChip.dataset.amount;
          }
        }
      });
    });

    if (dueCheckboxes.length && amountInput) {
      dueCheckboxes.forEach((cb) => {
        cb.addEventListener("change", () => {
          let sum = 0;
          dueCheckboxes.forEach((item) => {
            if (item.checked && dueMap[item.value]) {
              sum += parseFloat(dueMap[item.value]);
            }
          });
          if (sum > 0) {
            amountInput.value = sum.toFixed(2);
            amountInput.dispatchEvent(new Event("input"));
          }
        });
      });
    }

    syncPaymentSide();
  }

  const debtModeRadios = document.querySelectorAll('input[name="accounting_mode"]');
  if (debtModeRadios.length) {
    const toggleDebtFields = () => {
      const selected = document.querySelector('input[name="accounting_mode"]:checked');
      const attach = selected && selected.value === "attach_existing";
      const src = document.getElementById("id_source_entry")?.closest("p");
      const amt = document.getElementById("id_amount")?.closest("p");
      const dt = document.getElementById("id_date")?.closest("p");
      if (src) src.hidden = !attach;
      if (amt) amt.hidden = Boolean(attach);
      if (dt) dt.hidden = Boolean(attach);
    };
    debtModeRadios.forEach((r) => r.addEventListener("change", toggleDebtFields));
    toggleDebtFields();
  }

  const activitySelect = document.getElementById("id_activity");
  const donationFormCard = document.getElementById("formulaire-don");
  document.querySelectorAll("[data-select-activity]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (activitySelect) {
        activitySelect.value = btn.dataset.selectActivity;
      }
      if (donationFormCard) {
        donationFormCard.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
  });

  document.querySelectorAll("[data-copy-target]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const el = document.getElementById(btn.dataset.copyTarget);
      if (!el || !navigator.clipboard) return;
      try {
        await navigator.clipboard.writeText(el.textContent.trim());
        const original = btn.textContent;
        btn.textContent = "Copié ✓";
        setTimeout(() => {
          btn.textContent = original;
        }, 2000);
      } catch (_) {}
    });
  });

  const isStandalone =
    window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;
  const installBar = document.getElementById("pwa-install-bar");
  const installDialog = document.getElementById("pwa-install-dialog");
  const installButtons = document.querySelectorAll("[data-pwa-install]");
  const dismissButtons = document.querySelectorAll("[data-pwa-dismiss]");
  const closeDialogBtn = document.querySelector("[data-pwa-dialog-close]");

  if (!isStandalone && installButtons.length) {
    const isIos =
      /iPad|iPhone|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    const isAndroid = /Android/i.test(navigator.userAgent);
    let deferredPrompt = null;
    const isDismissed = () => {
      try {
        return localStorage.getItem("demeya_pwa_dismissed") === "1";
      } catch (_) {
        return false;
      }
    };
    const showTriggers = (showFloatingBar) => {
      document.querySelectorAll(".pwa-footer-btn").forEach((btn) => {
        btn.hidden = false;
      });
      if (installBar && showFloatingBar && !isDismissed()) {
        installBar.hidden = false;
      }
    };
    const hideAllInstall = () => {
      if (installBar) installBar.hidden = true;
      installButtons.forEach((btn) => {
        btn.hidden = true;
      });
    };

    if (isIos) {
      document.querySelectorAll(".pwa-ios-copy").forEach((el) => {
        el.hidden = false;
      });
      document.querySelectorAll(".pwa-other-copy").forEach((el) => {
        el.hidden = true;
      });
      showTriggers(true);
    } else if (isAndroid) {
      document.querySelectorAll(".pwa-android-copy").forEach((el) => {
        el.hidden = false;
      });
      document.querySelectorAll(".pwa-other-copy").forEach((el) => {
        el.hidden = true;
      });
      showTriggers(true);
    } else {
      showTriggers(false);
    }

    window.addEventListener("beforeinstallprompt", (event) => {
      event.preventDefault();
      deferredPrompt = event;
      showTriggers(true);
    });

    window.addEventListener("appinstalled", () => {
      deferredPrompt = null;
      hideAllInstall();
    });

    installButtons.forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (deferredPrompt) {
          deferredPrompt.prompt();
          try {
            const choice = await deferredPrompt.userChoice;
            if (choice && choice.outcome === "accepted") {
              hideAllInstall();
            }
          } catch (_) {}
          deferredPrompt = null;
          return;
        }
        if (installDialog && typeof installDialog.showModal === "function") {
          installDialog.showModal();
        }
      });
    });

    dismissButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        if (installBar) installBar.hidden = true;
        try {
          localStorage.setItem("demeya_pwa_dismissed", "1");
        } catch (_) {}
      });
    });

    if (closeDialogBtn && installDialog) {
      closeDialogBtn.addEventListener("click", () => installDialog.close());
    }
    if (installDialog) {
      installDialog.addEventListener("click", (event) => {
        if (event.target === installDialog) installDialog.close();
      });
    }
  }

  document.querySelectorAll('.form input[type="password"]').forEach((input) => {
    if (input.parentElement && input.parentElement.classList.contains("pw-wrap")) return;
    const wrap = document.createElement("div");
    wrap.className = "pw-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pw-toggle";
    btn.setAttribute("aria-pressed", "false");
    btn.textContent = "Afficher";
    btn.addEventListener("click", () => {
      const hidden = input.type === "password";
      input.type = hidden ? "text" : "password";
      btn.setAttribute("aria-pressed", String(hidden));
      btn.textContent = hidden ? "Masquer" : "Afficher";
    });
    wrap.appendChild(btn);
  });
});
