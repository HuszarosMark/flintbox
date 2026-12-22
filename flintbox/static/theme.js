// Runs before the page draws (no flash of the wrong theme); a file, not inline, so the content policy can forbid inline scripts.
document.documentElement.dataset.theme = localStorage.getItem("flintbox.theme") || (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
