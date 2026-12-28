// Las pantallas secundarias conservan los formularios y los controles de la plantilla de Keycloak.
(() => {
  "use strict";
  const assets = new URL("brand/", document.currentScript.src);
  const url = size => new URL("pacc-09-v2-" + size + ".png", assets).href;

  function showBrand() {
    const inherited = document.getElementById("kc-header-wrapper");
    let image = document.querySelector(".access-scene .brand img");
    if (inherited) {
      if (!document.title.includes("PACC")) document.title = document.title + " PACC";
      inherited.className = "pacc-brand";
      image = new Image(64, 64);
      image.alt = "PACC";
      image.srcset = url(256) + " 2x";
      image.src = url(128);
      inherited.replaceChildren(image);
      document.querySelector('link[rel="icon"][href$="/img/favicon.ico"]')?.remove();
      for (const size of [16, 32, 48, 180]) {
        const link = document.createElement("link");
        link.rel = size === 180 ? "apple-touch-icon" : "icon";
        link.type = "image/png";
        link.sizes = size + "x" + size;
        link.href = url(size);
        document.head.append(link);
      }
    }
    if (!image) return;
    const fallback = () => {
      const label = document.createElement("span");
      label.className = "brand-name";
      label.textContent = "PACC";
      image.replaceWith(label);
    };
    image.addEventListener("error", fallback, { once: true });
    if (image.complete && !image.naturalWidth) fallback();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", showBrand, { once: true });
  else showBrand();
})();
