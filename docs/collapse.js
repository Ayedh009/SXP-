/* بطاقات الشارت: مقفلة، تنفتح وتنقفل بالضغط على العنوان، وزر «افتح الكل» فوقها. */
(function () {
  "use strict";
  var side = document.querySelector("aside.side");
  if (!side) return;
  var cards = Array.prototype.slice.call(side.querySelectorAll("section.card"));
  var all = document.createElement("button");
  all.type = "button";
  all.className = "allbtn";

  function isOpen(card) { return !card.classList.contains("shut"); }
  function sync() {
    cards.forEach(function (c) { c.querySelector("h2").setAttribute("aria-expanded", isOpen(c)); });
    all.textContent = cards.every(isOpen) ? "▴ اقفل الكل" : "▾ افتح الكل";
  }
  function set(card, open) {
    card.classList.toggle("shut", !open);
  }

  cards.forEach(function (card) {
    var head = card.querySelector("h2");
    head.classList.add("fold");
    head.setAttribute("role", "button");
    head.tabIndex = 0;
    set(card, false);
    function flip() { set(card, !isOpen(card)); sync(); }
    head.addEventListener("click", flip);
    head.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(); }
    });
  });
  all.addEventListener("click", function () {
    var open = !cards.every(isOpen);
    cards.forEach(function (c) { set(c, open); });
    sync();
  });
  side.insertBefore(all, side.firstChild);
  sync();
})();
