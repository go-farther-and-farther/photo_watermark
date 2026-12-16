// 样片只在手动切换时变化，便于对照拍摄参数。
const scenes = document.querySelectorAll(".scenes figure");
const controls = document.querySelector(".controls");
const [previous, next] = controls.querySelectorAll("button");
const number = value => String(value).padStart(2, "0");
let current = 0;

function showScene(index) {
  scenes[current].setAttribute("aria-hidden", "true");
  current = (index + scenes.length) % scenes.length;
  scenes[current].removeAttribute("aria-hidden");
  controls.querySelector("b").textContent = number(current + 1);
  controls.style.setProperty("--progress", (current + 1) / scenes.length * 100 + "%");
}

controls.querySelector(".total").textContent = number(scenes.length);
previous.addEventListener("click", () => showScene(current - 1));
next.addEventListener("click", () => showScene(current + 1));
controls.addEventListener("keydown", event => {
  if (event.key === "ArrowLeft") previous.click();
  if (event.key === "ArrowRight") next.click();
});
showScene(0);
controls.hidden = false;

const menu = document.querySelector(".menu");
const navigation = document.querySelector("#navigation");
menu.hidden = false;

function setMenu(open) {
  navigation.classList.toggle("open", open);
  menu.setAttribute("aria-expanded", String(open));
}

menu.addEventListener("click", () => setMenu(!navigation.classList.contains("open")));
document.addEventListener("click", event => {
  if (!menu.contains(event.target)) setMenu(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && navigation.classList.contains("open")) {
    setMenu(false);
    menu.focus();
  }
});

// 不支持对话框时仍可通过原始链接打开成片和截图。
const viewer = document.querySelector("dialog");
if (viewer.showModal) {
  const preview = viewer.querySelector("img");
  for (const link of document.querySelectorAll(".gallery a, .screen")) {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      preview.src = link.href;
      preview.alt = link.querySelector("img").alt;
      viewer.showModal();
    });
  }
  viewer.addEventListener("click", event => {
    if (event.target !== preview) viewer.close();
  });
}
