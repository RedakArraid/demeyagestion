// L'application peut être installée sur les navigateurs compatibles.
// Aucune page authentifiée ni donnée privée ne sont mises en cache.
if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("/sw.js", {scope: "/"}).catch(() => {});
}
