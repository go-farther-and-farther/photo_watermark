// 效果由访客手动切换，保留同一张原图，便于对照边框。
const samples = document.querySelector(".sample-controls");
const choices = [...samples.querySelectorAll("button")];
const targetOf = control => document.getElementById(control.getAttribute("aria-controls"));

function showSample(button) {
  for (const choice of choices) {
    choice.setAttribute("aria-pressed", String(choice === button));
    targetOf(choice).hidden = choice !== button;
  }
}

for (const button of choices) {
  button.addEventListener("click", () => showSample(button));
}
samples.addEventListener("keydown", event => {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  event.preventDefault();
  const direction = event.key === "ArrowRight" ? 1 : -1;
  const next = choices[(choices.indexOf(event.target) + direction + choices.length) % choices.length];
  next.focus();
  showSample(next);
});
samples.hidden = false;

// 每份指南都有可分享的地址，支持返回、前进。关闭脚本时仍可连续阅读三份指南。
const guides = [...document.querySelectorAll(".guide-links a")];
function showGuide(active) {
  for (const link of guides) {
    link.setAttribute("aria-current", link === active ? "location" : "false");
    targetOf(link).hidden = link !== active;
  }
}

function readGuideLink() {
  const linked = guides.find(link => link.hash === location.hash);
  if (linked) showGuide(linked);
}
showGuide(guides[0]);
readGuideLink();
window.addEventListener("hashchange", readGuideLink);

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
      preview.alt = link.querySelector("img")?.alt || link.getAttribute("aria-label");
      viewer.showModal();
    });
  }
  viewer.addEventListener("click", event => {
    if (event.target !== preview) viewer.close();
  });
}
