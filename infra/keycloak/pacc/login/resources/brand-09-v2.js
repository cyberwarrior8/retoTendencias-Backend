(() => {
  "use strict";

  function showBrand() {
    const image = document.querySelector(".access-scene .brand img");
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
