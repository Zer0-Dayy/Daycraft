try {
  if ((document.documentElement.dataset.preferred || localStorage.getItem("daycraft-theme")) === "light") {
    document.documentElement.dataset.theme = "light";
    document.querySelector('meta[name="theme-color"]').content = "#f1f2ef";
  }
} catch {
  // A browser that blocks storage can still switch themes for the current page.
}
