// Shared by every diagram: the dark theme on "?dark", and the page's height for render.sh.
if (location.search.includes("dark")) document.documentElement.classList.add("dark");
addEventListener("load", () => {
  document.documentElement.dataset.height = Math.ceil(document.body.getBoundingClientRect().height);
});
